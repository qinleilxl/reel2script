"""One bounded sprite per opened episode, sampled from the normalized video clock."""

import math
import tempfile
from pathlib import Path
from sqlalchemy import select
from app.config import settings
from app.errors import AppError
from app.media.storage import Storage
from app.media.processing import ffmpeg
from app.models import tables as t
from app.workers.runtime import stage


def generate_thumbnails(lease):
    config, storage = settings(), Storage(settings())
    with lease.factory() as db:
        run = db.get(t.AnalysisRun, lease.run_id)
        episode = db.get(t.Episode, run.episode_id)
        playback = db.scalar(
            select(t.MediaAsset).where(
                t.MediaAsset.episode_id == episode.id,
                t.MediaAsset.kind == "playback",
                t.MediaAsset.status == "ready",
            )
        )
        if not playback or episode.deleted_at:
            raise AppError("MEDIA_NOT_READY", "视频尚未就绪或剧集已删除", 409)
        episode_id, project_id, owner, source_id, duration, playback_key = (
            episode.id,
            episode.project_id,
            run.owner_id,
            episode.source_media_asset_id,
            episode.duration_ms,
            playback.r2_key,
        )

    def generate(_, checkpoint):
        count = min(24, max(1, math.ceil(duration / 2000)))
        columns, rows = min(6, count), math.ceil(count / 6)
        with tempfile.TemporaryDirectory(dir=config.work_dir) as directory:
            source, output = Path(directory) / "playback.mp4", Path(directory) / "sprite.jpg"
            storage.download(playback_key, source)
            checkpoint()
            ffmpeg(
                config,
                ["-i", str(source)],
                [
                    "-an",
                    "-vf",
                    f"fps={count * 1000 / duration}:start_time=0,scale=160:100:force_original_aspect_ratio=decrease,pad=160:100:(ow-iw)/2:(oh-ih)/2,tile={columns}x{rows}",
                    "-frames:v",
                    "1",
                    "-q:v",
                    "3",
                    str(output),
                ],
            )
            checkpoint()
            key = f"owners/{owner}/episodes/{episode_id}/thumbnails/{source_id}/sprite.jpg"
            storage.upload(output, key, "image/jpeg")
            metadata = {
                "source_asset_id": source_id,
                "sprite_width": columns * 160,
                "sprite_height": rows * 100,
                "frames": [
                    {
                        "time_ms": round(i * duration / count),
                        "x": (i % columns) * 160,
                        "y": (i // columns) * 100,
                        "width": 160,
                        "height": 100,
                    }
                    for i in range(count)
                ],
            }
            with lease.factory() as db:
                episode = db.get(t.Episode, episode_id)
                if episode.deleted_at or db.get(t.Project, project_id).deleted_at:
                    storage.delete(key)
                    raise AppError("NOT_FOUND", "项目或剧集已删除", 404)
                asset = db.scalar(select(t.MediaAsset).where(t.MediaAsset.r2_key == key))
                if not asset:
                    asset = t.MediaAsset(
                        owner_id=owner,
                        episode_id=episode_id,
                        project_id=project_id,
                        kind="thumbnail_sprite",
                        r2_key=key,
                        mime_type="image/jpeg",
                        size_bytes=output.stat().st_size,
                        status="ready",
                        metadata_json=metadata,
                    )
                    db.add(asset)
                db.flush()
                asset_id = asset.id
                db.commit()
            return {"sprite_asset_id": asset_id}

    stage(
        lease, "preparing_thumbnails", {"source_asset_id": source_id, "pipeline": "thumbnail-1.0"}, generate
    )
    return "ready"
