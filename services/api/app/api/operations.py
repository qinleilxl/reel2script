"""Owner-scoped operational summary, with no signed URLs, raw content, or account data."""

import shutil
from pathlib import Path
from decimal import Decimal
from fastapi import APIRouter, Request
from sqlalchemy import select, func
from pydantic import Field
from app.models import tables as t
from app.api.dependencies import db_for, user_for
from app.providers.budget import totals
from app.config import settings
from app.errors import AppError
from app.schemas.script import StrictModel
from app.time_utils import as_utc
from app.workers.runtime import TERMINAL

router = APIRouter(prefix="/api/v1")


@router.get("/operations/status")
def operations(request: Request):
    db, user = db_for(request), user_for(request)
    query = (
        select(t.AnalysisRun.state, func.count())
        .where(t.AnalysisRun.owner_id == user.id)
        .group_by(t.AnalysisRun.state)
    )
    states = dict(db.execute(query).all())
    oldest = db.scalar(
        select(func.min(t.AnalysisRun.created_at)).where(
            t.AnalysisRun.owner_id == user.id, t.AnalysisRun.state == "queued"
        )
    )
    durations = db.execute(
        select(
            t.ModelUsage.stage_key,
            func.count(),
            func.avg(t.ModelUsage.elapsed_ms),
            func.max(t.ModelUsage.elapsed_ms),
        )
        .join(t.AnalysisRun)
        .where(t.AnalysisRun.owner_id == user.id)
        .group_by(t.ModelUsage.stage_key)
    ).all()
    cleanups = db.scalar(
        select(func.count())
        .select_from(t.AnalysisRun)
        .where(
            t.AnalysisRun.owner_id == user.id,
            t.AnalysisRun.kind == "cleanup",
            t.AnalysisRun.state == "failed",
        )
    )
    disk = shutil.disk_usage(Path(settings().work_dir) if Path(settings().work_dir).exists() else Path.cwd())
    budget = totals(db, user.id)
    alerts = []
    if oldest and (t.now() - as_utc(oldest)).total_seconds() > 120:
        alerts.append({"code": "QUEUE_WAIT", "message": "有任务已排队超过两分钟，请检查处理服务。"})
    if cleanups:
        alerts.append(
            {"code": "CLEANUP_FAILED", "message": f"有 {cleanups} 项删除清理失败，请查看任务记录并重试。"}
        )
    if disk.free < 1024**3 or disk.free / disk.total < 0.05:
        alerts.append({"code": "DISK_LOW", "message": "处理服务可用空间不足，请先清理或扩容。"})
    return {
        "alerts": alerts,
        "states": states,
        "active": sum(n for state, n in states.items() if state not in TERMINAL),
        "oldest_queued_seconds": max(0, (t.now() - as_utc(oldest)).total_seconds()) if oldest else None,
        "stages": [
            {"stage": key, "calls": n, "mean_ms": round(mean), "max_ms": maximum}
            for key, n, mean, maximum in durations
        ],
        "failed_cleanups": cleanups,
        "disk_free_bytes": disk.free,
        "disk_free_ratio": disk.free / disk.total,
        "budget": {
            "mode": settings().model_budget_mode,
            "estimated_spent_cny": str(budget["spent"]),
            "held_cny": str(budget["held"]),
            "unknown_calls": budget["unknown"],
        },
    }


class BudgetReconciliation(StrictModel):
    amount_cny: Decimal = Field(ge=0, max_digits=18, decimal_places=6)
    note: str = Field(min_length=10, max_length=1000)


@router.post("/budget-reservations/{ticket_id}/reconcile")
def reconcile_budget(ticket_id: str, body: BudgetReconciliation, request: Request):
    db, user = db_for(request), user_for(request)
    db.scalar(select(t.User).where(t.User.id == user.id).with_for_update(key_share=True))
    ticket = db.scalar(
        select(t.ModelBudgetReservation)
        .where(t.ModelBudgetReservation.id == ticket_id, t.ModelBudgetReservation.owner_id == user.id)
        .with_for_update()
    )
    if not ticket:
        raise AppError("NOT_FOUND", "费用记录不存在", 404)
    if ticket.state != "unknown":
        raise AppError("EDIT_CONFLICT", "仅可核对未知费用；刷新后重试", 409)
    ticket.state, ticket.settled_cny, ticket.resolution_note, ticket.updated_at = (
        "settled",
        body.amount_cny,
        body.note,
        t.now(),
    )
    return {
        "id": ticket.id,
        "state": ticket.state,
        "settled_cny": str(ticket.settled_cny),
        "source": "user_reported_bill",
    }


@router.get("/budget-reservations")
def unknown_budgets(request: Request):
    db, user = db_for(request), user_for(request)
    tickets = db.scalars(
        select(t.ModelBudgetReservation)
        .where(t.ModelBudgetReservation.owner_id == user.id, t.ModelBudgetReservation.state == "unknown")
        .order_by(t.ModelBudgetReservation.created_at)
        .limit(100)
    ).all()
    legacy = db.scalars(
        select(t.ModelUsage)
        .join(t.AnalysisRun)
        .where(
            t.AnalysisRun.owner_id == user.id,
            t.ModelUsage.budget_reservation_id.is_(None),
            t.ModelUsage.estimated_cost.is_(None),
        )
        .order_by(t.ModelUsage.created_at)
        .limit(100)
    ).all()
    items = [
        {
            "id": row.id,
            "source": "reservation",
            "stage": row.stage_key,
            "created_at": row.created_at,
            "reserved_cny": str(row.reserved_cny) if row.reserved_cny is not None else None,
        }
        for row in tickets
    ]
    items += [
        {
            "id": row.id,
            "source": "legacy_usage",
            "stage": row.stage_key,
            "created_at": row.created_at,
            "reserved_cny": None,
        }
        for row in legacy
    ]
    items.sort(key=lambda item: as_utc(item["created_at"]))
    return {"items": items[:100], "total": totals(db, user.id)["unknown"]}


@router.post("/model-usages/{usage_id}/reconcile")
def reconcile_legacy_usage(usage_id: str, body: BudgetReconciliation, request: Request):
    db, user = db_for(request), user_for(request)
    db.scalar(select(t.User).where(t.User.id == user.id).with_for_update(key_share=True))
    usage = db.scalar(
        select(t.ModelUsage)
        .join(t.AnalysisRun)
        .where(t.ModelUsage.id == usage_id, t.AnalysisRun.owner_id == user.id)
        .with_for_update(of=t.ModelUsage)
    )
    if not usage:
        raise AppError("NOT_FOUND", "费用记录不存在", 404)
    if usage.budget_reservation_id or usage.estimated_cost is not None:
        raise AppError("EDIT_CONFLICT", "该记录已核对，不能重复结算", 409)
    run = db.get(t.AnalysisRun, usage.run_id)
    episode = db.get(t.Episode, run.episode_id)
    ticket = t.ModelBudgetReservation(
        owner_id=user.id,
        project_id=episode.project_id,
        run_id=run.id,
        stage_key=usage.stage_key,
        state="settled",
        settled_cny=body.amount_cny,
        resolution_note=body.note,
    )
    db.add(ticket)
    db.flush()
    usage.budget_reservation_id = ticket.id
    return {
        "id": ticket.id,
        "state": "settled",
        "settled_cny": str(body.amount_cny),
        "source": "user_reported_bill",
    }
