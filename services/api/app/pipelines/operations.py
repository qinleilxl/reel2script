import tempfile
from pathlib import Path
from sqlalchemy import select
from app.models import tables as t
from app.schemas.script import Script
from app.config import settings
from app.errors import AppError
from app.media.storage import Storage
from app.media.processing import probe, sha256
from app.importers.network import SafeFetcher
from app.importers.resolvers import unseal
from app.exporters.documents import export_book
from app.workers.runtime import stage
from app.pipelines.media import prepare_media


def import_media(lease):
    config = settings()
    storage = Storage(config)
    with lease.factory() as db:
        run = db.get(t.AnalysisRun, lease.run_id)
        record = db.get(t.URLImport, run.config_json["import_id"])
        record_id, episode_id, owner_id = record.id, record.episode_id, record.owner_id
        source_ref = record.source_ref
        record.state = "transferring"
        db.commit()

    def transfer(_, checkpoint):
        url = unseal(source_ref, owner_id, config)
        with tempfile.TemporaryDirectory(dir=config.work_dir) as directory:
            source = Path(directory) / "source.media"
            size, mime = SafeFetcher(
                [h.strip() for h in config.direct_media_hosts.split(",") if h.strip()]
            ).download(url, source, config.max_file_bytes, lambda: checkpoint())
            probe(source, config)
            key = f"owners/{owner_id}/episodes/{episode_id}/imports/{record_id}/source.media"
            storage.upload(source, key, mime)
            with lease.factory() as db:
                asset = db.scalar(select(t.MediaAsset).where(t.MediaAsset.r2_key == key))
                if not asset:
                    asset = t.MediaAsset(
                        owner_id=owner_id,
                        episode_id=episode_id,
                        kind="source",
                        r2_key=key,
                        size_bytes=size,
                        mime_type=mime,
                        sha256=sha256(source),
                        metadata_json={"import_id": record_id},
                    )
                    db.add(asset)
                    db.flush()
                episode = db.get(t.Episode, episode_id)
                episode.source_media_asset_id = asset.id
                episode.state = "validating"
                db.commit()
            return {"asset_id": asset.id}

    try:
        stage(lease, "transferring", {"import_id": record_id}, transfer)
        prepare_media(lease)
        with lease.factory() as db:
            record = db.get(t.URLImport, record_id)
            record.state, record.source_ref = "ready", ""
            db.commit()
        return "ready"
    except Exception as error:
        with lease.factory() as db:
            record = db.get(t.URLImport, record_id)
            record.state = "failed"
            record.reason_code = error.code if isinstance(error, AppError) else "IMPORT_FAILED"
            db.commit()
        raise


def export_version(lease):
    config = settings()
    with lease.factory() as db:
        run = db.get(t.AnalysisRun, lease.run_id)
        record = db.get(t.Export, run.config_json["export_id"])
        export_id, format, owner = record.id, record.format, run.owner_id
        payload = record.input_json
        if payload:
            entries = [
                (item["episode_no"], Script.model_validate(item["script"])) for item in payload["episodes"]
            ]
            title = payload["title"]
        else:
            # Drain existing immutable export jobs created before the current-draft migration.
            versions = run.config_json.get("book_versions") or [
                {
                    "episode_id": run.episode_id,
                    "version_id": record.script_version_id,
                    "episode_no": run.config_json.get(
                        "episode_no", db.get(t.Episode, run.episode_id).episode_no
                    ),
                }
            ]
            entries = []
            for item in versions:
                version = db.get(t.ScriptVersion, item["version_id"])
                if not version or version.episode_id != item["episode_id"]:
                    raise AppError("NOT_FOUND", "原导出输入已不可用", 404)
                entries.append((item["episode_no"], Script.model_validate(version.snapshot)))
            title = run.config_json.get("book_title")

    def generate(_, checkpoint):
        extension = "zip" if format == "srt" else format
        mime = {
            "json": "application/json",
            "txt": "text/plain; charset=utf-8",
            "srt": "application/zip",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }[format]
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / f"剧本.{extension}"
            export_book(entries, file, format, title)
            checkpoint()
            key = f"owners/{owner}/exports/{export_id}.{extension}"
            Storage(config).upload(file, key, mime)
            with lease.factory() as db:
                record = db.get(t.Export, export_id)
                record.r2_key, record.state = key, "ready"
                db.commit()
        return {"export_id": export_id}

    try:
        stage(lease, "exporting", {"export_id": export_id, "format": format}, generate)
    except Exception:
        with lease.factory() as db:
            db.get(t.Export, export_id).state = "failed"
            db.commit()
        raise
    return "ready"
