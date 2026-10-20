from typing import Literal
from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import select
from app.api.dependencies import db_for, user_for, project_for
from app.config import settings
from app.errors import AppError
from app.models import tables as t
from app.schemas.script import StrictModel
from app.providers.qwen import QwenOmni
from app.workers.runtime import TERMINAL

router = APIRouter(prefix="/api/v1")


class BatchInput(StrictModel):
    quality: Literal["fast", "balanced", "accurate"] = "balanced"
    episode_ids: list[str] = Field(min_length=1, max_length=1000)
    max_model_cost_cny: float = Field(default=20, gt=0)
    replace_existing: bool = False


def output(batch):
    return {
        "id": batch.id,
        "project_id": batch.project_id,
        "state": batch.state,
        "items": batch.items,
        "max_parallel": max(1, settings().max_parallel_jobs),
        "quality": batch.quality,
    }


@router.post("/projects/{project_id}/generation-batches")
def create_batch(project_id: str, body: BatchInput, request: Request):
    db, user = db_for(request), user_for(request)
    project_for(db, user.id, project_id, True)
    if len(set(body.episode_ids)) != len(body.episode_ids):
        raise AppError("INVALID_BATCH", "选择的剧集重复", 422)
    episodes = db.scalars(
        select(t.Episode)
        .where(
            t.Episode.project_id == project_id,
            t.Episode.id.in_(body.episode_ids),
            t.Episode.deleted_at.is_(None),
        )
        .order_by(t.Episode.episode_no)
    ).all()
    if len(episodes) != len(body.episode_ids):
        raise AppError("NOT_FOUND", "选择中包含不存在的剧集", 404)
    if body.replace_existing or any(
        not (episode.current_script_id or episode.current_version_id) for episode in episodes
    ):
        QwenOmni(settings())
    running = db.scalar(
        select(t.SeriesBatch).where(
            t.SeriesBatch.project_id == project_id, t.SeriesBatch.state.in_(["running", "paused"])
        )
    )
    if running:
        raise AppError("BATCH_ALREADY_ACTIVE", "本作品已有整部任务，请继续原任务", 409)
    batch = t.SeriesBatch(
        project_id=project_id,
        owner_id=user.id,
        quality=body.quality,
        max_model_cost_cny=min(body.max_model_cost_cny, settings().max_model_cost_per_episode_cny),
        items=[
            {
                "episode_id": e.id,
                "episode_no": e.episode_no,
                "title": e.title,
                "state": "skipped"
                if (e.current_script_id or e.current_version_id) and not body.replace_existing
                else "waiting_upload",
                "current_script_id": e.current_script_id,
                "replace_existing": body.replace_existing,
            }
            for e in episodes
        ],
    )
    if all(item["state"] == "skipped" for item in batch.items):
        batch.state = "completed"
    db.add(batch)
    db.flush()
    return output(batch)


@router.get("/projects/{project_id}/generation-batches")
def batches(project_id: str, request: Request):
    db, user = db_for(request), user_for(request)
    project_for(db, user.id, project_id)
    return [
        output(b)
        for b in db.scalars(
            select(t.SeriesBatch)
            .where(t.SeriesBatch.project_id == project_id)
            .order_by(t.SeriesBatch.created_at.desc())
        ).all()
    ]


@router.post("/projects/{project_id}/generation-batches/{batch_id}/{action}")
def batch_action(
    project_id: str, batch_id: str, action: Literal["pause", "resume", "retry", "cancel"], request: Request
):
    from copy import deepcopy

    db, user = db_for(request), user_for(request)
    project_for(db, user.id, project_id, True)
    batch = db.scalar(
        select(t.SeriesBatch)
        .where(
            t.SeriesBatch.id == batch_id,
            t.SeriesBatch.project_id == project_id,
            t.SeriesBatch.owner_id == user.id,
        )
        .with_for_update()
    )
    if not batch:
        raise AppError("NOT_FOUND", "整部任务不存在", 404)
    if action == "pause" and batch.state == "running":
        batch.state = "paused"
    elif action == "resume" and batch.state == "paused":
        batch.state = "running"
    elif action == "cancel" and batch.state in {"running", "paused"}:
        items = deepcopy(batch.items)
        for item in items:
            if item.get("job_id"):
                job = db.get(t.AnalysisRun, item["job_id"])
                if job.state not in TERMINAL:
                    job.cancel_requested_at = t.now()
                    if not job.lease_owner:
                        job.state = "cancelled"
            if item["state"] not in {"ready", "skipped", "failed"}:
                item["state"] = "cancelled"
        batch.items, batch.state = items, "cancelled"
    elif action == "retry" and batch.state == "completed_with_errors":
        # Reuse failed run checkpoints and the same paid request record when possible.
        items = deepcopy(batch.items)
        for item in items:
            if item["state"] != "failed":
                continue
            job = db.get(t.AnalysisRun, item.get("job_id")) if item.get("job_id") else None
            if job and job.lease_owner:
                raise AppError("RUN_ALREADY_ACTIVE", "失败任务仍在退出，请稍后重试", 409)
            # Only enqueue at bounded admission, not all failed tasks at once.
            item["retry_job_id"] = item.pop("job_id", None)
            item["state"], item["error"] = "waiting_upload", None
        batch.items, batch.state = items, "running"
    else:
        raise AppError("INVALID_BATCH_STATE", "任务状态已变化，请刷新", 409)
    return output(batch)


@router.get("/projects/{project_id}/screenplay-book")
def book(project_id: str, request: Request):
    db, user = db_for(request), user_for(request)
    project = project_for(db, user.id, project_id)
    # Only the manifest; expanded episodes fetch their own current screenplay.
    rows = db.execute(
        select(t.Episode, t.CurrentScript.id, t.CurrentScript.revision)
        .outerjoin(
            t.CurrentScript,
            t.CurrentScript.episode_id == t.Episode.id,
        )
        .where(t.Episode.project_id == project_id, t.Episode.deleted_at.is_(None))
        .order_by(t.Episode.episode_no)
    ).all()
    return {
        "project_id": project_id,
        "name": project.name,
        "episodes": [
            {
                "episode_id": e.id,
                "episode_no": e.episode_no,
                "title": e.title,
                "current_script_id": current_id,
                "revision": revision,
            }
            for e, current_id, revision in rows
        ],
    }
