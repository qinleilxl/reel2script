"""Deletion worker: revoke access first, then purge private objects and redact derived content."""

import shutil
from pathlib import Path
from sqlalchemy import select, delete, or_
from app.config import settings
from app.media.storage import Storage
from app.models import tables as t


def clean_project(lease):
    config = settings()
    with lease.factory() as db:
        run = db.get(t.AnalysisRun, lease.run_id)
        project = db.get(t.Project, run.config_json["project_id"])
        only_episode = run.config_json.get("episode_id")
        episodes = db.scalars(
            select(t.Episode).where(
                t.Episode.project_id == project.id, t.Episode.id == only_episode if only_episode else True
            )
        ).all()
        episode_ids = [e.id for e in episodes]
        runs = db.scalars(select(t.AnalysisRun).where(t.AnalysisRun.episode_id.in_(episode_ids))).all()
        if any(r.id != lease.run_id and r.lease_owner for r in runs):
            from app.errors import AppError

            raise AppError("DELETION_WAITING_FOR_WORKER", "后台任务仍在停止，请稍后重试删除", 409, True)
        run_ids = [r.id for r in runs]
        assets = db.scalars(
            select(t.MediaAsset).where(
                or_(
                    t.MediaAsset.episode_id.in_(episode_ids),
                    t.MediaAsset.project_id == project.id if not only_episode else False,
                )
            )
        ).all()
        all_episode_ids = db.scalars(select(t.Episode.id).where(t.Episode.project_id == project.id)).all()
        exports = db.scalars(
            select(t.Export).where(
                or_(
                    t.Export.episode_id.in_(all_episode_ids),
                    t.Export.project_id == project.id,
                )
            )
        ).all()
        if only_episode:
            legacy_export_jobs = db.scalars(
                select(t.AnalysisRun).where(
                    t.AnalysisRun.episode_id.in_(all_episode_ids),
                    t.AnalysisRun.kind == "export",
                )
            ).all()
            affected_legacy_exports = {
                job.config_json.get("export_id")
                for job in legacy_export_jobs
                if any(
                    item.get("episode_id") in episode_ids for item in job.config_json.get("book_versions", [])
                )
            }
            exports = [
                item
                for item in exports
                if item.episode_id in episode_ids
                or item.id in affected_legacy_exports
                or any(
                    entry["episode_id"] in episode_ids
                    for entry in (item.input_json or {}).get("episodes", [])
                )
            ]
        export_ids = [item.id for item in exports]
        if only_episode:
            affected_runs = [
                job
                for job in legacy_export_jobs
                if job.config_json.get("export_id") in export_ids and job.id not in run_ids
            ]
            if any(job.lease_owner for job in affected_runs):
                from app.errors import AppError

                raise AppError(
                    "DELETION_WAITING_FOR_WORKER", "相关整部导出仍在停止，请稍后重试删除", 409, True
                )
            runs.extend(affected_runs)
            run_ids.extend(job.id for job in affected_runs)
        role_ids = (
            db.scalars(select(t.Character.id).where(t.Character.project_id == project.id)).all()
            if not only_episode
            else []
        )
        current_ids = db.scalars(
            select(t.CurrentScript.id).where(t.CurrentScript.episode_id.in_(episode_ids))
        ).all()
        uploads = db.scalars(select(t.UploadSession).where(t.UploadSession.episode_id.in_(episode_ids))).all()
        # A genuinely empty project has no remote objects; no cloud credentials are needed.
        storage = (
            Storage(config)
            if assets or exports or uploads or any(r.kind != "cleanup" for r in runs)
            else None
        )
        from botocore.exceptions import ClientError

        for upload in uploads:
            if upload.multipart_state and upload.status != "completed":
                lease.check()
                try:
                    storage.abort_multipart(upload.r2_key, upload.multipart_state)
                except ClientError as error:
                    if str(error.response["Error"]["Code"]) not in {"NoSuchUpload", "404"}:
                        raise
        object_keys = (
            [a.r2_key for a in assets]
            + [
                e.r2_key
                or f"owners/{project.owner_id}/exports/{e.id}.{'zip' if e.format == 'srt' else e.format}"
                for e in exports
            ]
            + [u.r2_key for u in uploads]
        )
        for key in set(object_keys):
            lease.check()
            storage.delete(key)
        for run_id in run_ids:
            for prefix in [f"runs/{run_id}/", f"owners/{project.owner_id}/runs/{run_id}/"]:
                if storage:
                    storage.delete_prefix(prefix)
            shutil.rmtree(Path(config.work_dir) / run_id, ignore_errors=True)
        for episode_id in episode_ids:
            if storage:
                storage.delete_prefix(f"owners/{project.owner_id}/episodes/{episode_id}/")
        for ticket in db.scalars(
            select(t.ModelBudgetReservation).where(t.ModelBudgetReservation.run_id.in_(run_ids))
        ):
            ticket.resolution_note = None
        # Keep task/cost tombstones without script/media payloads; no customer content survives here.
        scenes = db.scalars(select(t.ScriptScene).where(t.ScriptScene.episode_id.in_(episode_ids))).all()
        scene_ids = [s.id for s in scenes]
        segments = db.scalars(select(t.ScriptSegment).where(t.ScriptSegment.scene_id.in_(scene_ids))).all()
        segment_ids = [s.id for s in segments]
        for model, condition in [
            (t.SegmentEvidence, t.SegmentEvidence.segment_id.in_(segment_ids)),
            (t.SegmentRevision, t.SegmentRevision.segment_id.in_(segment_ids)),
            (t.ReviewIssue, t.ReviewIssue.episode_id.in_(episode_ids)),
            (t.ScriptSegment, t.ScriptSegment.id.in_(segment_ids)),
            (t.ScriptScene, t.ScriptScene.id.in_(scene_ids)),
            (t.CurrentScript, t.CurrentScript.episode_id.in_(episode_ids)),
            (t.EvidenceItem, t.EvidenceItem.run_id.in_(run_ids)),
            (t.ASRUtterance, t.ASRUtterance.run_id.in_(run_ids)),
            (t.SubtitleCue, t.SubtitleCue.run_id.in_(run_ids)),
            (t.VADInterval, t.VADInterval.run_id.in_(run_ids)),
            (t.VerificationRun, t.VerificationRun.run_id.in_(run_ids)),
            (t.GenerationPreview, t.GenerationPreview.run_id.in_(run_ids)),
            (t.Export, t.Export.id.in_(export_ids)),
        ]:
            db.execute(delete(model).where(condition))
        if not only_episode:
            db.execute(delete(t.SeriesBatch).where(t.SeriesBatch.project_id == project.id))
            db.execute(delete(t.Character).where(t.Character.project_id == project.id))
        else:
            asset_ids = {asset.id for asset in assets}
            for person in db.scalars(
                select(t.Character).where(
                    t.Character.project_id == project.id, t.Character.avatar_asset_id.in_(asset_ids)
                )
            ):
                person.avatar_asset_id, person.updated_at = None, t.now()
                person.revision += 1
            if project.cover_asset_id in asset_ids:
                project.cover_asset_id = None
        for prior_run in runs:
            prior_run.config_json = {
                k: v
                for k, v in prior_run.config_json.items()
                if k not in {"project_context", "book_title", "book_versions"}
            }
        for version in db.scalars(select(t.ScriptVersion).where(t.ScriptVersion.episode_id.in_(episode_ids))):
            version.snapshot = {"deleted": True}
        for stage in db.scalars(select(t.StageExecution).where(t.StageExecution.run_id.in_(run_ids))):
            stage.result_json, stage.artifact_key = None, None
        for record in db.scalars(select(t.URLImport).where(t.URLImport.episode_id.in_(episode_ids))):
            record.source_ref, record.source_url_masked = "", "deleted"
        for upload in uploads:
            upload.filename, upload.multipart_state, upload.status = "", {}, "deleted"
        for asset in assets:
            asset.status, asset.metadata_json = "deleted", {}
        for episode in episodes:
            episode.state, episode.current_version_id, episode.current_script_id = "deleted", None, None
            episode.title = "已删除剧集"
        scoped_ids = set(
            [
                *episode_ids,
                *run_ids,
                *export_ids,
                *role_ids,
                *current_ids,
                *(a.id for a in assets),
                *(u.id for u in uploads),
            ]
        )
        if not only_episode:
            scoped_ids.add(project.id)

        def includes_deleted(value):
            if isinstance(value, dict):
                return any(includes_deleted(item) for item in value.values())
            if isinstance(value, list):
                return any(includes_deleted(item) for item in value)
            return isinstance(value, str) and value in scoped_ids

        for record in db.scalars(select(t.Idempotency).where(t.Idempotency.owner_id == project.owner_id)):
            if includes_deleted(record.response):
                record.response = {
                    "error": {"code": "RESOURCE_DELETED", "message": "原请求对象已删除", "retryable": False}
                }
                record.status_code = 410
        if not only_episode:
            project.name, project.authorized_use_scope = "已删除项目", None
            project.description, project.genre, project.cover_asset_id = "", "", None
        db.commit()
    return "ready"
