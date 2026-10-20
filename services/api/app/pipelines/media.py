from pathlib import Path
import shutil
from sqlalchemy import select
from app.config import settings
from app.errors import AppError
from app.media.storage import Storage
from app.media.processing import probe, prepare, sha256
from app.models.tables import MediaAsset, Episode
from app.workers.runtime import stage


def prepare_media(lease):
    config = settings()
    with lease.factory() as db:
        from app.models.tables import AnalysisRun

        run = db.get(AnalysisRun, lease.run_id)
        episode = db.get(Episode, run.episode_id)
        asset = db.get(MediaAsset, episode.source_media_asset_id)
        if not asset:
            raise AppError("INVALID_MEDIA", "该集没有视频素材", 409)
        asset_id, episode_id, owner_id, size = asset.id, episode.id, asset.owner_id, asset.size_bytes
        if asset.status == "ready":
            return asset.metadata_json

    def process(_, checkpoint):
        storage = Storage(config)
        directory = Path(config.work_dir) / lease.run_id
        directory.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(directory).free < size * 4 + 256 * 1024 * 1024:
            raise AppError("DISK_QUOTA", "临时磁盘空间不足", 503)
        with lease.factory() as db:
            asset = db.get(MediaAsset, asset_id)
            staging_key = asset.r2_key
            source_metadata = asset.metadata_json.copy()
        source = directory / "source.media"
        actual = storage.download(staging_key, source)
        if actual != size:
            raise AppError("INVALID_MEDIA", "媒体实际体积发生变化，拒绝分析", 422)
        checkpoint()
        info = probe(source, config)
        artifacts = prepare(source, directory, info, config)
        prefix = f"owners/{owner_id}/episodes/{episode_id}/{asset_id}"
        immutable_source = prefix + "/source.media"
        storage.copy(staging_key, immutable_source, "application/octet-stream")
        derived = [("playback", artifacts["playback"], "video/mp4", prefix + "/playback.mp4")]
        if artifacts["audio"]:
            derived.append(("audio", artifacts["audio"], "audio/wav", prefix + "/audio.wav"))
        metadata = {
            **source_metadata,
            **info,
            "mapping": artifacts["mapping"],
            "audio_offset_ms": artifacts["audio_offset_ms"],
            "playback_key": derived[0][3],
            "audio_key": derived[1][3] if len(derived) > 1 else None,
        }
        for kind, path, mime, key in derived:
            if path == source:
                storage.copy(immutable_source, key, mime)
            else:
                storage.upload(path, key, mime)
        checkpoint()
        with lease.factory() as db:
            asset = db.get(MediaAsset, asset_id)
            asset.r2_key, asset.status, asset.sha256 = immutable_source, "ready", sha256(source)
            asset.duration_ms, asset.metadata_json = info["duration_ms"], metadata
            episode = db.get(Episode, episode_id)
            episode.duration_ms, episode.state = info["duration_ms"], "ready"
            for kind, path, mime, key in derived:
                if not db.scalar(select(MediaAsset).where(MediaAsset.r2_key == key)):
                    db.add(
                        MediaAsset(
                            owner_id=owner_id,
                            episode_id=episode_id,
                            kind=kind,
                            r2_key=key,
                            mime_type=mime,
                            size_bytes=path.stat().st_size,
                            sha256=sha256(path),
                            duration_ms=info["duration_ms"],
                            status="ready",
                            metadata_json={"mapping": artifacts["mapping"]},
                        )
                    )
            db.commit()
        if staging_key != immutable_source:
            storage.delete(staging_key)
        shutil.rmtree(directory, ignore_errors=True)
        return metadata

    return stage(lease, "preparing", {"asset_id": asset_id, "pipeline": "media-1.1"}, process)
