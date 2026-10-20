from fastapi import APIRouter, Request
from sqlalchemy import select, func, or_
from app.api.dependencies import db_for, user_for, episode_for
from app.config import settings
from app.errors import AppError
from app.models import tables as t
from app.providers.qwen import QwenOmni
from app.schemas.api import AnalyzeInput, RangeInput
from app.schemas.script import Evidence, ReviewIssue
from app.schemas.current import CurrentScriptOutput, current_view
from app.schemas.screenplay import Screenplay
from app.exporters.screenplay import format_screenplay
from app.pipelines.persistence import current_script, regeneration_range
from app.workers.runtime import TERMINAL

router = APIRouter(prefix="/api/v1")


def create_job(db, owner, episode, kind, config):
    if kind in ("analyze", "range") and config.get("candidate_only"):
        raise AppError(
            "OBSOLETE_GENERATION_REQUEST", "旧候选任务已停用，请使用当前稿生成流程或独立测试项目", 409
        )
    if kind in ("analyze", "range"):
        from app.pipelines.series import QUALITY_EFFORT

        config = {
            **config,
            "reasoning_effort": config.get(
                "reasoning_effort", QUALITY_EFFORT.get(config.get("quality", "balanced"), "low")
            ),
        }
    if kind in ("analyze", "range") and "project_context" not in config:
        from app.pipelines.context import project_context

        context = project_context(db, episode, owner)
        if kind == "range" and (episode.current_script_id or episode.current_version_id):
            source = current_script(db, episode)
            if source:
                context["characters"] = [c.model_dump() for c in source.characters]
        config = {**config, "project_context": context}
    if kind in ("analyze", "range") and db.scalar(
        select(t.AnalysisRun.id).where(
            t.AnalysisRun.episode_id == episode.id,
            t.AnalysisRun.kind.in_(["analyze", "range"]),
            or_(t.AnalysisRun.state.not_in(TERMINAL), t.AnalysisRun.lease_owner.is_not(None)),
        )
    ):
        raise AppError("RUN_ALREADY_ACTIVE", "这一集已有任务正在处理", 409)
    active = db.scalar(
        select(func.count())
        .select_from(t.AnalysisRun)
        .where(
            t.AnalysisRun.owner_id == owner,
            t.AnalysisRun.kind.in_(["analyze", "range"]),
            or_(t.AnalysisRun.state.not_in(TERMINAL), t.AnalysisRun.lease_owner.is_not(None)),
        )
    )
    if kind in ("analyze", "range") and active >= settings().max_parallel_jobs:
        raise AppError("RUN_ALREADY_ACTIVE", "已有任务正在处理，请等待完成或取消", 409)
    run = t.AnalysisRun(owner_id=owner, episode_id=episode.id, kind=kind, config_json=config)
    db.add(run)
    db.flush()
    db.add(t.Outbox(run_id=run.id))
    return {
        "job_id": run.id,
        "run_id": run.id,
        "episode_id": episode.id,
        "state": "queued",
        "next_poll_after_ms": 2000,
    }


@router.post("/episodes/{episode_id}/analyze")
def analyze(episode_id: str, body: AnalyzeInput, request: Request):
    db, user = db_for(request), user_for(request)
    episode = episode_for(db, user.id, episode_id, True)
    asset = db.get(t.MediaAsset, episode.source_media_asset_id) if episode.source_media_asset_id else None
    if not asset or asset.status != "ready":
        raise AppError("MEDIA_NOT_READY", "视频尚未完成校验", 409)
    from app.pipelines.context import project_context

    context = project_context(db, episode, user.id)
    config = settings()
    QwenOmni(config)
    return create_job(
        db,
        user.id,
        episode,
        "analyze",
        {
            **body.model_dump(),
            "replace_current": True,
            "project_context": context,
            "max_model_cost_cny": min(body.max_model_cost_cny, config.max_model_cost_per_episode_cny),
        },
    )


def job_for(db, owner, job_id):
    job = db.scalar(select(t.AnalysisRun).where(t.AnalysisRun.id == job_id, t.AnalysisRun.owner_id == owner))
    if not job:
        raise AppError("NOT_FOUND", "任务不存在", 404)
    episode_for(db, owner, job.episode_id)
    return job


@router.get("/jobs/{job_id}")
def job_status(job_id: str, request: Request):
    db = db_for(request)
    job = job_for(db, user_for(request).id, job_id)
    stages = db.scalars(
        select(t.StageExecution)
        .where(t.StageExecution.run_id == job.id)
        .order_by(t.StageExecution.created_at)
    ).all()
    usages = db.scalars(select(t.ModelUsage).where(t.ModelUsage.run_id == job.id)).all()
    return {
        "job_id": job.id,
        "run_id": job.id,
        "episode_id": job.episode_id,
        "project_id": db.get(t.Episode, job.episode_id).project_id,
        "state": job.state,
        "current_stage": job.current_stage,
        "error": job.error_json,
        "cancel_requested": job.cancel_requested_at is not None,
        "stages": [
            {
                "key": s.stage_key,
                "attempt": s.attempt,
                "status": s.status,
                "provider_task_id": s.provider_task_id,
            }
            for s in stages
        ],
        "usages": [
            {
                "model": u.model,
                "stage": u.stage_key,
                "request_id": u.request_id,
                "usage": u.billed_units,
                "elapsed_ms": u.elapsed_ms,
                "estimated_cost_cny": u.estimated_cost,
                "price_version": u.price_version,
            }
            for u in usages
        ],
        "cost_cny": sum(u.estimated_cost for u in usages)
        if usages and all(u.estimated_cost is not None for u in usages)
        else None,
        "result_current_script_id": job.config_json.get("result_current_script_id"),
        "result_revision": job.config_json.get("result_revision"),
        "quality": job.config_json.get("quality", "fast"),
        "reasoning_effort": job.config_json.get("reasoning_effort", "none"),
    }


@router.get("/episodes/{episode_id}/jobs")
def episode_jobs(episode_id: str, request: Request):
    db = db_for(request)
    episode_for(db, user_for(request).id, episode_id)
    return [
        {
            "job_id": r.id,
            "state": r.state,
            "kind": r.kind,
            "current_stage": r.current_stage,
            "error": r.error_json,
        }
        for r in db.scalars(
            select(t.AnalysisRun)
            .where(t.AnalysisRun.episode_id == episode_id)
            .order_by(t.AnalysisRun.created_at.desc())
        ).all()
    ]


@router.post("/jobs/{job_id}/cancel")
def cancel(job_id: str, request: Request):
    job = job_for(db_for(request), user_for(request).id, job_id)
    if job.state not in TERMINAL:
        job.cancel_requested_at = t.now()
        if not job.lease_owner:
            job.state = "cancelled"
    return {"state": job.state, "cancel_requested": True}


@router.post("/jobs/{job_id}/retry")
def retry(job_id: str, request: Request):
    db = db_for(request)
    job = job_for(db, user_for(request).id, job_id)
    if job.state not in ("failed", "blocked", "cancelled") or job.lease_owner:
        raise AppError("RUN_ALREADY_ACTIVE", "任务仍在执行或已完成", 409)
    if (
        db.scalar(
            select(func.count())
            .select_from(t.AnalysisRun)
            .where(t.AnalysisRun.owner_id == job.owner_id, t.AnalysisRun.state.not_in(TERMINAL))
        )
        >= settings().max_parallel_jobs
    ):
        raise AppError("RUN_ALREADY_ACTIVE", "当前处理配额已占用", 409)
    job.state, job.error_json, job.cancel_requested_at = "queued", None, None
    outbox = db.scalar(select(t.Outbox).where(t.Outbox.run_id == job.id))
    outbox.status, outbox.next_attempt_at = "pending", t.now()
    return {"job_id": job.id, "state": "queued"}


@router.get("/episodes/{episode_id}/current-script", response_model=CurrentScriptOutput)
@router.get("/episodes/{episode_id}/script", response_model=CurrentScriptOutput)
def script(episode_id: str, request: Request):
    db = db_for(request)
    episode = episode_for(db, user_for(request).id, episode_id)
    result = current_script(db, episode)
    if result is None:
        raise AppError("SCRIPT_NOT_READY", "尚无真实分析剧本，请导入视频并开始解析", 409)
    return current_view(result)


@router.get("/episodes/{episode_id}/evidence/{evidence_id}", response_model=Evidence)
def evidence(episode_id: str, evidence_id: str, request: Request):
    current = script(episode_id, request)
    item = next((e for e in current.evidence if e.id == evidence_id), None)
    if not item:
        raise AppError("NOT_FOUND", "证据不存在", 404)
    return item


@router.get("/episodes/{episode_id}/screenplay", response_model=Screenplay)
def screenplay(episode_id: str, request: Request):
    db = db_for(request)
    episode = episode_for(db, user_for(request).id, episode_id)
    source = current_script(db, episode)
    if not source:
        raise AppError("SCRIPT_NOT_READY", "剧本尚未生成", 409)
    return format_screenplay(source, episode.episode_no)


@router.get("/episodes/{episode_id}/review-issues", response_model=list[ReviewIssue])
def issues(
    episode_id: str,
    request: Request,
    status: str | None = None,
    severity: str | None = None,
    kind: str | None = None,
):
    current = script(episode_id, request)
    return [
        i
        for i in current.review_issues
        if (status is None or i.status == status)
        and (severity is None or i.severity == severity)
        and (kind is None or i.kind == kind)
    ]


@router.post("/episodes/{episode_id}/reanalyze-range")
def reanalyze(episode_id: str, body: RangeInput, request: Request):
    db, user = db_for(request), user_for(request)
    episode = episode_for(db, user.id, episode_id, True)
    current = current_script(db, episode)
    if not current or current.revision != body.expected_revision:
        raise AppError("EDIT_CONFLICT", "当前稿已被其他窗口修改，请刷新后重试", 409)
    if not episode.duration_ms or not body.start_ms < body.end_ms <= episode.duration_ms:
        raise AppError("INVALID_MEDIA", "重新识别区间无效", 422)
    begin, end, _ = regeneration_range(current, body.start_ms, body.end_ms)
    if (begin, end) != (body.start_ms, body.end_ms):
        raise AppError("REGENERATION_RANGE_CHANGED", "替换范围须完整覆盖相交条目，请先查看区间影响", 409)
    QwenOmni(settings())
    return create_job(
        db,
        user.id,
        episode,
        "range",
        {
            **body.model_dump(),
            "replace_current": True,
            "mode": "subtitle_timeline",
            "max_model_cost_cny": settings().max_model_cost_per_episode_cny,
        },
    )


@router.post("/episodes/{episode_id}/regeneration-range-preview")
def preview_regeneration_range(episode_id: str, body: RangeInput, request: Request):
    db, user = db_for(request), user_for(request)
    episode = episode_for(db, user.id, episode_id)
    current = current_script(db, episode)
    if not current or current.revision != body.expected_revision:
        raise AppError("EDIT_CONFLICT", "当前稿已变化，请刷新后重试", 409)
    if not 0 <= body.start_ms < body.end_ms <= current.duration_ms:
        raise AppError("INVALID_TIMELINE", "区间必须在视频时长内", 422)
    begin, end, overlaps = regeneration_range(current, body.start_ms, body.end_ms)
    return {
        "start_ms": begin,
        "end_ms": end,
        "affected_count": len(overlaps),
        "segments": [
            {"id": s.id, "text": s.text, "start_ms": s.start_ms, "end_ms": s.end_ms} for s in overlaps
        ],
    }
