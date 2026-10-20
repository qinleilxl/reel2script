"""Private user images and real-video reference frames. No generated faces or recognition calls."""

import base64
import binascii
from io import BytesIO
from pathlib import Path
import tempfile
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlalchemy import select
from PIL import Image, ImageOps, UnidentifiedImageError
from app.api.dependencies import db_for, user_for, episode_for, project_for
from app.api.analysis import create_job
from app.config import settings
from app.errors import AppError
from app.media.storage import Storage
from app.media.processing import ffmpeg
from app.models import tables as t
from app.schemas.script import StrictModel
from app.workers.runtime import TERMINAL

router = APIRouter(prefix="/api/v1")


class ImageInput(StrictModel):
    data: str = Field(max_length=900000)


class ReferenceFrame(StrictModel):
    at_ms: int = Field(ge=0)


def attach_image(db, user_id, project_id, asset_id):
    if not asset_id:
        return
    asset = db.get(t.MediaAsset, asset_id)
    if (
        not asset
        or asset.owner_id != user_id
        or asset.status != "ready"
        or not asset.mime_type.startswith("image/")
    ):
        raise AppError("INVALID_IMAGE", "图片不存在或无访问权限", 422)
    if asset.project_id and asset.project_id != project_id:
        raise AppError("INVALID_IMAGE", "图片属于其他项目", 422)
    if asset.episode_id:
        episode = episode_for(db, user_id, asset.episode_id)
        if episode.project_id != project_id:
            raise AppError("INVALID_IMAGE", "图片属于其他项目", 422)
    asset.project_id = project_id


def store_image(db, owner, file, project_id=None, episode_id=None, kind="reference_image", metadata=None):
    asset_id = t.uid()
    key = f"owners/{owner}/images/{asset_id}.webp"
    Storage(settings()).upload(file, key, "image/webp")
    row = t.MediaAsset(
        id=asset_id,
        owner_id=owner,
        episode_id=episode_id,
        project_id=project_id,
        kind=kind,
        r2_key=key,
        mime_type="image/webp",
        size_bytes=file.stat().st_size,
        status="ready",
        metadata_json=metadata or {},
    )
    db.add(row)
    db.flush()
    return {"id": row.id, **(metadata or {})}


@router.post("/images", status_code=201)
def upload_image(body: ImageInput, request: Request):
    try:
        raw = base64.b64decode(body.data, validate=True)
    except (ValueError, binascii.Error):
        raise AppError("INVALID_IMAGE", "无法读取图片文件", 422)
    if not 0 < len(raw) <= 650000:
        raise AppError("INVALID_IMAGE", "图片压缩后须不超过 650KB", 422)
    try:
        image = Image.open(BytesIO(raw))
        if image.width * image.height > 20000000:
            raise AppError("INVALID_IMAGE", "图片尺寸过大", 422)
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((1200, 1200))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "image.webp"
            image.save(path, "WEBP", quality=86)
            return store_image(
                db_for(request),
                user_for(request).id,
                path,
                metadata={"width": image.width, "height": image.height},
            )
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise AppError("INVALID_IMAGE", "请使用有效的 JPG、PNG 或 WebP 图片", 422)


@router.get("/images/{asset_id}")
def image(asset_id: str, request: Request):
    db, user = db_for(request), user_for(request)
    asset = db.get(t.MediaAsset, asset_id)
    if (
        not asset
        or asset.owner_id != user.id
        or asset.status != "ready"
        or not asset.mime_type.startswith("image/")
    ):
        raise AppError("NOT_FOUND", "图片不存在", 404)
    if asset.episode_id:
        episode_for(db, user.id, asset.episode_id)
    if asset.project_id:
        project_for(db, user.id, asset.project_id)
    return RedirectResponse(Storage(settings()).sign_get(asset.r2_key), status_code=307)


@router.post("/episodes/{episode_id}/reference-images", status_code=201)
def reference_image(episode_id: str, body: ReferenceFrame, request: Request):
    db, user, config = db_for(request), user_for(request), settings()
    episode = episode_for(db, user.id, episode_id, True)
    if not episode.duration_ms or body.at_ms >= episode.duration_ms:
        raise AppError("INVALID_TIMELINE", "请选择视频时长内的画面", 422)
    asset = db.scalar(
        select(t.MediaAsset).where(
            t.MediaAsset.episode_id == episode_id,
            t.MediaAsset.kind == "playback",
            t.MediaAsset.status == "ready",
        )
    )
    if not asset:
        raise AppError("MEDIA_NOT_READY", "视频尚未准备完成", 409)
    with tempfile.TemporaryDirectory(dir=config.work_dir) as directory:
        source, output = Path(directory) / "playback.mp4", Path(directory) / "frame.webp"
        Storage(config).download(asset.r2_key, source)
        ffmpeg(
            config,
            ["-ss", str(body.at_ms / 1000), "-i", str(source)],
            ["-frames:v", "1", "-vf", "scale=600:600:force_original_aspect_ratio=decrease", str(output)],
        )
        return store_image(
            db,
            user.id,
            output,
            episode.project_id,
            episode.id,
            metadata={"at_ms": body.at_ms, "source_asset_id": episode.source_media_asset_id},
        )


@router.get("/episodes/{episode_id}/thumbnails")
def thumbnails(episode_id: str, request: Request):
    db, user = db_for(request), user_for(request)
    episode = episode_for(db, user.id, episode_id)
    asset = db.scalar(
        select(t.MediaAsset).where(
            t.MediaAsset.episode_id == episode_id,
            t.MediaAsset.kind == "thumbnail_sprite",
            t.MediaAsset.status == "ready",
            t.MediaAsset.metadata_json["source_asset_id"].as_string() == episode.source_media_asset_id,
        )
    )
    if asset:
        return {"state": "ready", "sprite_asset_id": asset.id, **asset.metadata_json}
    job = db.scalar(
        select(t.AnalysisRun)
        .where(t.AnalysisRun.episode_id == episode_id, t.AnalysisRun.kind == "thumbnails")
        .order_by(t.AnalysisRun.created_at.desc())
    )
    return {
        "state": "preparing" if job and job.state not in TERMINAL else "failed" if job else "missing",
        "frames": [],
        "job_id": job.id if job else None,
    }


@router.post("/episodes/{episode_id}/thumbnails")
def prepare_thumbnails(episode_id: str, request: Request):
    db, user = db_for(request), user_for(request)
    episode = episode_for(db, user.id, episode_id, True)
    if not episode.duration_ms:
        raise AppError("MEDIA_NOT_READY", "视频尚未准备完成", 409)
    existing = thumbnails(episode_id, request)
    if existing["state"] in {"ready", "preparing"}:
        return existing
    return create_job(db, user.id, episode, "thumbnails", {"asset_id": episode.source_media_asset_id})
