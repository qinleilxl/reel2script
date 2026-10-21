"""Atomic, conservative estimated budget admission; never promises provider hard billing caps."""

from decimal import Decimal
from sqlalchemy import select, func
from app.models import tables as t
from app.errors import AppError
from app.time_utils import as_utc


def amount(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.000001"))


def totals(db, owner, project=None, run=None):
    tickets = select(t.ModelBudgetReservation).where(t.ModelBudgetReservation.owner_id == owner)
    legacy = (
        select(t.ModelUsage)
        .join(t.AnalysisRun)
        .join(t.Episode)
        .where(t.AnalysisRun.owner_id == owner, t.ModelUsage.budget_reservation_id.is_(None))
    )
    if project:
        tickets = tickets.where(t.ModelBudgetReservation.project_id == project)
        legacy = legacy.where(t.Episode.project_id == project)
    if run:
        tickets = tickets.where(t.ModelBudgetReservation.run_id == run)
        legacy = legacy.where(t.AnalysisRun.id == run)
    # SQL aggregates keep admission independent of a user's billing history size.
    rows = tickets.subquery()
    summary = db.execute(
        select(
            func.coalesce(func.sum(rows.c.settled_cny), 0),
            func.coalesce(func.sum(rows.c.reserved_cny).filter(rows.c.state.in_(["held", "unknown"])), 0),
            func.count().filter(rows.c.state == "unknown"),
        )
    ).one()
    old = legacy.subquery()
    historical = db.execute(
        select(
            func.coalesce(func.sum(old.c.estimated_cost), 0),
            func.count().filter(old.c.estimated_cost.is_(None)),
        )
    ).one()
    return {
        "spent": amount(summary[0]) + amount(historical[0]),
        "held": amount(summary[1]),
        "unknown": summary[2] + historical[1],
    }


def reserve(lease, key, config):
    with lease.factory() as db:
        initial = db.get(t.AnalysisRun, lease.run_id)
        if not initial:
            raise AppError("LEASE_LOST", "任务已不存在", 409)
        # Same owner -> project order as API admission. NO KEY UPDATE allows child FK inserts.
        db.scalar(select(t.User).where(t.User.id == initial.owner_id).with_for_update(key_share=True))
        episode = db.get(t.Episode, initial.episode_id)
        if not episode:
            raise AppError("LEASE_LOST", "剧集已不存在，未发送模型请求", 409)
        project = db.scalar(
            select(t.Project).where(t.Project.id == episode.project_id).with_for_update(key_share=True)
        )
        run = db.scalar(
            select(t.AnalysisRun)
            .where(t.AnalysisRun.id == lease.run_id)
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if (
            not run
            or not project
            or project.owner_id != run.owner_id
            or not run.lease_expires_at
            or as_utc(run.lease_expires_at) <= t.now()
            or run.lease_owner != lease.owner
            or run.cancel_requested_at
            or project.deleted_at
            or episode.deleted_at
        ):
            raise AppError("LEASE_LOST", "任务已停止或移交，未发送模型请求", 409)
        reservation = (
            amount(config.omni_call_reservation_cny) if config.omni_call_reservation_cny is not None else None
        )
        if config.model_budget_mode == "enforce":
            if (
                reservation is None
                or config.price_version == "unconfigured"
                or not config.model_unit_prices.get(config.omni_model)
            ):
                raise AppError(
                    "BUDGET_UNCONFIGURED", "预算拦截需要明确单次预留、价格版本和模型费率，未发送请求", 409
                )
            for values, limit in [
                (
                    totals(db, run.owner_id, run=run.id),
                    run.config_json.get("max_model_cost_cny", config.max_model_cost_per_episode_cny),
                ),
                (totals(db, run.owner_id, project=project.id), config.project_model_budget_cny),
                (totals(db, run.owner_id), config.owner_model_budget_cny),
            ]:
                if values["unknown"]:
                    raise AppError("BUDGET_UNKNOWN", "存在费用未确认的调用，请先核对费用；未发送请求", 409)
                if limit is not None and values["spent"] + values["held"] + reservation > amount(limit):
                    raise AppError("BUDGET_EXCEEDED", "预计费用与并发预留已达到预算，未发送请求", 409)
        ticket = t.ModelBudgetReservation(
            owner_id=run.owner_id,
            project_id=project.id,
            run_id=run.id,
            stage_key=key,
            lease_owner=lease.owner,
            reserved_cny=reservation,
        )
        db.add(ticket)
        db.commit()
        return ticket.id


def settle(db, ticket_id, cost):
    ticket = db.scalar(
        select(t.ModelBudgetReservation).where(t.ModelBudgetReservation.id == ticket_id).with_for_update()
    )
    if ticket and ticket.state in {"held", "unknown"} and ticket.resolution_note is None:
        ticket.state = "unknown" if cost is None else "settled"
        ticket.settled_cny = None if cost is None else amount(cost)
        ticket.updated_at = t.now()


def mark_unknown(lease, ticket_id):
    with lease.factory() as db:
        settle(db, ticket_id, None)
        db.commit()
