"""Single owned import manifest, optimistic atomic arrangement and explicit generation handoff."""

import hashlib
import json
from copy import deepcopy
from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import select, or_
from app.api.dependencies import db_for, user_for, project_for
from app.config import settings
from app.errors import AppError
from app.models import tables as t
from app.schemas.script import StrictModel
from app.workers.runtime import TERMINAL

router = APIRouter(prefix="/api/v1")


@router.get("/projects/{project_id}/import-confirmations/{request_key}")
def recover_confirmation(project_id: str, request_key: str, request: Request):
    db, user = db_for(request), user_for(request)
    # Serialize with the original POST, including a lost response still being committed.
    db.scalar(select(t.User).where(t.User.id == user.id).with_for_update(key_share=True))
    project_for(db, user.id, project_id)
    cached = db.get(t.Idempotency, (user.id, request_key))
    if cached is None:
        return {"status": "not_submitted"}
    result = cached.response
    batch_id = result.get("batch", {}).get("id")
    batch = db.get(t.SeriesBatch, batch_id) if batch_id else None
    if not batch or batch.project_id != project_id or batch.owner_id != user.id:
        raise AppError("NOT_FOUND", "此确认记录不属于当前项目", 404)
    return {"status": "completed", "result": result}


def episodes_for(db, project_id, lock=False):
    query = (
        select(t.Episode)
        .where(t.Episode.project_id == project_id, t.Episode.deleted_at.is_(None))
        .order_by(t.Episode.episode_no)
    )
    return db.scalars(query.with_for_update(key_share=True) if lock else query).all()


def order_token(episodes):
    value = [(e.id, e.episode_no, e.title) for e in episodes]
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def manifest(db, project):
    episodes = episodes_for(db, project.id)
    ids = [e.id for e in episodes]
    assets = {
        a.id: a
        for a in db.scalars(
            select(t.MediaAsset).where(t.MediaAsset.episode_id.in_(ids), t.MediaAsset.kind == "source")
        )
    }
    batches = db.scalars(
        select(t.SeriesBatch).where(
            t.SeriesBatch.project_id == project.id, t.SeriesBatch.state.in_(["running", "paused"])
        )
    ).all()
    prepare_jobs = {}
    for job in db.scalars(
        select(t.AnalysisRun)
        .where(t.AnalysisRun.episode_id.in_(ids), t.AnalysisRun.kind.in_(["prepare", "import"]))
        .order_by(t.AnalysisRun.created_at.desc())
    ):
        prepare_jobs.setdefault(job.episode_id, job)
    active = db.scalar(
        select(t.AnalysisRun.id).where(
            t.AnalysisRun.episode_id.in_(ids),
            t.AnalysisRun.kind.in_(["analyze", "range"]),
            or_(t.AnalysisRun.state.not_in(TERMINAL), t.AnalysisRun.lease_owner.is_not(None)),
        )
    )
    return {
        "project_id": project.id,
        "order_token": order_token(episodes),
        "active_generation": bool(active),
        "active_batch": {"id": batches[0].id, "state": batches[0].state} if batches else None,
        "episodes": [
            {
                "id": e.id,
                "episode_no": e.episode_no,
                "title": e.title,
                "state": e.state,
                "duration_ms": e.duration_ms,
                "source_media_asset_id": e.source_media_asset_id,
                "current_script_id": e.current_script_id,
                "review_completed_at": e.review_completed_at,
                "updated_at": e.updated_at,
                "filename": assets[e.source_media_asset_id].metadata_json.get("original_filename")
                if e.source_media_asset_id in assets
                else None,
                "prepare_job_id": prepare_jobs[e.id].id if e.id in prepare_jobs else None,
                "prepare_error": prepare_jobs[e.id].error_json if e.id in prepare_jobs else None,
                "size_bytes": assets[e.source_media_asset_id].size_bytes
                if e.source_media_asset_id in assets
                else None,
            }
            for e in episodes
        ],
    }


@router.get("/projects/{project_id}/import-manifest")
def import_manifest(project_id: str, request: Request):
    db, user = db_for(request), user_for(request)
    return manifest(db, project_for(db, user.id, project_id))


class NewImport(StrictModel):
    client_id: str = Field(min_length=1, max_length=100)
    title: str = Field(default="", max_length=200)


class ReserveImports(StrictModel):
    expected_token: str
    items: list[NewImport] = Field(min_length=1, max_length=1000)


@router.post("/projects/{project_id}/import-reservations")
def reserve_imports(project_id: str, body: ReserveImports, request: Request):
    db, user = db_for(request), user_for(request)
    project = project_for(db, user.id, project_id, True)
    episodes = episodes_for(db, project.id)
    if order_token(episodes) != body.expected_token:
        raise AppError("ORDER_CONFLICT", "其他窗口已修改素材列表，请载入最新列表后再上传", 409)
    if len({i.client_id for i in body.items}) != len(body.items):
        raise AppError("INVALID_BATCH", "文件标识重复", 422)
    if len(episodes) + len(body.items) > settings().max_episodes:
        raise AppError("QUOTA_EXCEEDED", "文件数超过项目集数限额", 409)
    used = {e.episode_no for e in episodes}
    free = iter(n for n in range(1, 1001) if n not in used)
    # These are parking numbers. The explicit confirmation commits the visible order.
    created = []
    for item in body.items:
        episode = t.Episode(project_id=project.id, episode_no=next(free), title=item.title)
        db.add(episode)
        db.flush()
        created.append({"client_id": item.client_id, "episode_id": episode.id})
    project.updated_at = t.now()
    return {"created": created, "manifest": manifest(db, project)}


class ArrangedEpisode(StrictModel):
    episode_id: str
    title: str = Field(max_length=200)


class ArrangeImports(StrictModel):
    expected_token: str
    items: list[ArrangedEpisode] = Field(min_length=1, max_length=1000)


class ConfirmImports(ArrangeImports):
    quality: str = Field(default="balanced", pattern="^(fast|balanced|accurate)$")


def arrange(db, project, body):
    episodes = episodes_for(db, project.id)
    if order_token(episodes) != body.expected_token:
        raise AppError("ORDER_CONFLICT", "素材顺序或标题已被其他窗口修改，请载入最新列表后再确认", 409)
    by_id = {e.id: e for e in episodes}
    selected = [i.episode_id for i in body.items]
    if len(set(selected)) != len(selected) or set(selected) != set(by_id):
        raise AppError("INVALID_EPISODE_ORDER", "排序必须包含当前项目的全部剧集且不能重复", 422)
    ids = list(by_id)
    running_batch = db.scalar(
        select(t.SeriesBatch.id).where(
            t.SeriesBatch.project_id == project.id, t.SeriesBatch.state == "running"
        )
    )
    active = db.scalar(
        select(t.AnalysisRun.id).where(
            t.AnalysisRun.episode_id.in_(ids),
            t.AnalysisRun.kind.in_(["analyze", "range"]),
            or_(t.AnalysisRun.state.not_in(TERMINAL), t.AnalysisRun.lease_owner.is_not(None)),
        )
    )
    if active or running_batch:
        raise AppError(
            "GENERATION_ORDER_LOCKED", "请先暂停后续生成，并等待正在生成的剧集完成后再调整顺序", 409
        )
    episodes_for(db, project.id, True)
    # Two positive, disjoint number ranges avoid transient UNIQUE collisions on swaps.
    parking = max(e.episode_no for e in episodes) + len(episodes) + 1
    for index, episode in enumerate(episodes):
        episode.episode_no = parking + index
    db.flush()
    for index, item in enumerate(body.items, 1):
        by_id[item.episode_id].episode_no = index
        by_id[item.episode_id].title = item.title.strip()
        by_id[item.episode_id].updated_at = t.now()
    project.updated_at = t.now()
    db.flush()
    # Update visible numbering without rewriting frozen provenance or script snapshots.
    for batch in db.scalars(select(t.SeriesBatch).where(t.SeriesBatch.project_id == project.id)):
        items = deepcopy(batch.items)
        for item in items:
            if item["episode_id"] in by_id:
                episode = by_id[item["episode_id"]]
                item.update(episode_no=episode.episode_no, title=episode.title)
        batch.items = sorted(items, key=lambda i: i["episode_no"])
    db.flush()


@router.patch("/projects/{project_id}/episode-order")
def save_order(project_id: str, body: ArrangeImports, request: Request):
    db, user = db_for(request), user_for(request)
    project = project_for(db, user.id, project_id, True)
    arrange(db, project, body)
    return manifest(db, project)


@router.post("/projects/{project_id}/import-confirmations")
def confirm_imports(project_id: str, body: ConfirmImports, request: Request):
    from app.api.series import create_batch, BatchInput

    db, user = db_for(request), user_for(request)
    project = project_for(db, user.id, project_id, True)
    episodes = episodes_for(db, project.id)
    for e in episodes:
        asset = db.get(t.MediaAsset, e.source_media_asset_id) if e.source_media_asset_id else None
        if (
            not asset
            or asset.status not in {"pending", "ready"}
            or (e.state in {"failed", "blocked", "cancelled"} and not e.duration_ms)
        ):
            raise AppError("UPLOADS_INCOMPLETE", "请先完成所有视频上传，再确认生成", 409)
    arrange(db, project, body)
    # Paused legacy batches are superseded only after all admitted calls have exited.
    for old in db.scalars(
        select(t.SeriesBatch).where(t.SeriesBatch.project_id == project.id, t.SeriesBatch.state == "paused")
    ):
        old.state = "cancelled"
        old.items = [
            {**i, "state": "cancelled"} if i["state"] not in {"ready", "skipped", "failed"} else i
            for i in old.items
        ]
    db.flush()
    batch = create_batch(
        project_id,
        BatchInput(episode_ids=[i.episode_id for i in body.items], quality=body.quality),
        request,
    )
    return {"manifest": manifest(db, project), "batch": batch}
