import math
from datetime import timedelta
from pathlib import Path
from fastapi import APIRouter, Request
from sqlalchemy import select
from app.config import settings
from app.errors import AppError
from app.api.dependencies import db_for, user_for, episode_for
from app.models.tables import UploadSession, MediaAsset, AnalysisRun, Outbox, Project, now, uid
from app.media.storage import Storage
from app.schemas.api import UploadInput, CompleteUpload
from app.time_utils import as_utc

router = APIRouter(prefix="/api/v1")
ALLOWED = {".mp4": "video/mp4", ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".webm": "video/webm"}


def check_episode_uploadable(db, episode):
    if episode.source_media_asset_id or db.scalar(
        select(UploadSession).where(
            UploadSession.episode_id == episode.id,
            UploadSession.status == "pending",
            UploadSession.expires_at > now(),
        )
    ):
        raise AppError("EDIT_CONFLICT", "该集已有媒体或有效上传；请继续现有上传或新建集数", 409)


@router.post("/uploads/initiate")
def initiate(body: UploadInput, request: Request):
    db, user, config = db_for(request), user_for(request), settings()
    episode = episode_for(db, user.id, body.episode_id, True)
    check_episode_uploadable(db, episode)
    suffix = Path(body.filename).suffix.lower()
    if suffix not in ALLOWED or body.content_type != ALLOWED[suffix]:
        raise AppError("INVALID_MEDIA", "请上传 MP4、MOV、MKV 或 WebM 视频", 422)
    if body.size_bytes > config.max_file_bytes:
        raise AppError("MEDIA_TOO_LARGE", "文件超过当前试点限额", 413)
    storage = Storage(config)
    key = f"owners/{user.id}/staging/{uid()}{suffix}"
    upload = UploadSession(
        owner_id=user.id,
        episode_id=episode.id,
        r2_key=key,
        filename=Path(body.filename).name,
        expected_bytes=body.size_bytes,
        content_type=body.content_type,
        expires_at=now() + timedelta(hours=24),
    )
    if body.size_bytes > 32 * 1024 * 1024:
        upload.multipart_state = storage.multipart(key, body.content_type, body.size_bytes)
    else:
        upload.multipart_state = {}
    db.add(upload)
    db.flush()
    return upload_response(storage, upload)


def upload_response(storage, upload):
    return {
        "upload_id": upload.id,
        "strategy": "multipart" if upload.multipart_state else "put",
        "part_size": upload.multipart_state.get("part_size"),
        "parts": storage.sign_parts(upload.r2_key, upload.multipart_state) if upload.multipart_state else [],
        "url": None if upload.multipart_state else storage.sign_put(upload.r2_key, upload.content_type),
    }


@router.get("/uploads/{upload_id}")
def resume_upload(upload_id: str, request: Request):
    upload = db_for(request).get(UploadSession, upload_id)
    if not upload or upload.owner_id != user_for(request).id:
        raise AppError("NOT_FOUND", "上传不存在", 404)
    episode = episode_for(db_for(request), upload.owner_id, upload.episode_id)
    if upload.status == "completed":
        return completed_upload_response(db_for(request), upload, episode)
    if upload.status != "pending" or as_utc(upload.expires_at) <= now():
        raise AppError("UPLOAD_EXPIRED", "上传会话已过期，请重新上传", 410)
    return upload_response(Storage(settings()), upload)


def completed_upload_response(db, upload, episode):
    run = next(
        (
            run
            for run in db.scalars(
                select(AnalysisRun)
                .where(AnalysisRun.episode_id == episode.id, AnalysisRun.kind == "prepare")
                .order_by(AnalysisRun.created_at.desc())
            )
            if run.config_json.get("asset_id") == upload.asset_id
        ),
        None,
    )
    return {
        "status": "completed",
        "media_asset_id": upload.asset_id,
        "job_id": run.id if run else None,
        "state": episode.state,
    }


@router.post("/uploads/{upload_id}/complete")
def complete(upload_id: str, body: CompleteUpload, request: Request):
    db, user = db_for(request), user_for(request)
    upload = db.scalar(
        select(UploadSession)
        .where(UploadSession.id == upload_id, UploadSession.owner_id == user.id)
        .with_for_update()
    )
    if not upload:
        raise AppError("NOT_FOUND", "上传不存在", 404)
    episode = episode_for(db, user.id, upload.episode_id, True)
    if upload.status == "completed":
        return completed_upload_response(db, upload, episode)
    if as_utc(upload.expires_at) <= now():
        raise AppError("UPLOAD_EXPIRED", "上传会话已过期，请重新上传", 410)
    storage = Storage(settings())
    if upload.multipart_state:
        # Complete can succeed remotely then lose the response; HEAD makes retries safe.
        try:
            head = storage.head(upload.r2_key)
        except AppError:
            storage.complete_multipart(upload.r2_key, upload.multipart_state, body.parts)
            head = storage.head(upload.r2_key)
    else:
        head = storage.head(upload.r2_key)
    if head["ContentLength"] != upload.expected_bytes:
        raise AppError("INVALID_MEDIA", "实际对象大小与声明不一致", 422)
    if body.etag and head.get("ETag", "").strip('"') != body.etag.strip('"'):
        raise AppError("INVALID_MEDIA", "上传对象 ETag 不一致", 422)
    asset = MediaAsset(
        owner_id=user.id,
        episode_id=episode.id,
        kind="source",
        r2_key=upload.r2_key,
        mime_type=upload.content_type,
        size_bytes=upload.expected_bytes,
        metadata_json={"uploaded_at": now().isoformat(), "original_filename": upload.filename},
    )
    db.add(asset)
    db.flush()
    upload.status, upload.asset_id = "completed", asset.id
    episode.source_media_asset_id, episode.state = asset.id, "validating"
    episode.updated_at = now()
    db.get(Project, episode.project_id).updated_at = now()
    run = AnalysisRun(
        owner_id=user.id, episode_id=episode.id, kind="prepare", config_json={"asset_id": asset.id}
    )
    db.add(run)
    db.flush()
    db.add(Outbox(run_id=run.id))
    return {"media_asset_id": asset.id, "job_id": run.id, "state": "validating"}


@router.get("/episodes/{episode_id}/playback")
def playback(episode_id: str, request: Request):
    db = db_for(request)
    episode_for(db, user_for(request).id, episode_id)
    asset = db.scalar(
        select(MediaAsset).where(
            MediaAsset.episode_id == episode_id, MediaAsset.kind == "playback", MediaAsset.status == "ready"
        )
    )
    if not asset:
        raise AppError("MEDIA_NOT_READY", "视频尚未完成校验和播放准备", 409)
    ttl = settings().r2_signed_get_ttl_seconds
    return {
        "url": Storage(settings()).sign_get(asset.r2_key),
        "expires_in": ttl,
        "refresh_after_ms": math.floor(ttl * 0.8 * 1000),
        "duration_ms": asset.duration_ms,
    }
