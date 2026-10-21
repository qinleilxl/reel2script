"""Bounded metadata retention. Billable business keys and checkpoints are never deleted."""

from datetime import timedelta
from sqlalchemy import select, delete, or_
from app.models import tables as t

EXPIRED_REPLAY = {
    "error": {
        "code": "IDEMPOTENCY_EXPIRED",
        "message": "此编辑请求的重放窗口已结束，请刷新当前稿",
        "retryable": False,
    }
}


def maintain(db, config):
    limit = config.maintenance_batch_size
    stamp = t.now()
    counts = {}
    for model, condition, name in [
        (t.Session, t.Session.expires_at < stamp - timedelta(days=1), "sessions"),
        (t.LoginAttempt, t.LoginAttempt.created_at < stamp - timedelta(days=1), "login_attempts"),
    ]:
        ids = db.scalars(select(model.id).where(condition).order_by(model.created_at).limit(limit)).all()
        if ids:
            db.execute(delete(model).where(model.id.in_(ids)))
        counts[name] = len(ids)
    records = db.scalars(
        select(t.Idempotency)
        .where(t.Idempotency.expires_at <= stamp)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for record in records:
        record.response, record.status_code, record.expires_at = EXPIRED_REPLAY, 410, None
    counts["replay_payloads_redacted"] = len(records)
    abandoned = db.scalars(
        select(t.ModelBudgetReservation)
        .join(t.AnalysisRun)
        .where(
            t.ModelBudgetReservation.state == "held",
            or_(
                t.AnalysisRun.lease_owner.is_(None),
                t.AnalysisRun.lease_owner != t.ModelBudgetReservation.lease_owner,
                t.AnalysisRun.lease_expires_at < stamp,
            ),
        )
        .limit(limit)
        .with_for_update(of=t.ModelBudgetReservation, skip_locked=True)
    ).all()
    for ticket in abandoned:
        ticket.state, ticket.updated_at = "unknown", stamp
    counts["uncertain_model_calls"] = len(abandoned)
    return counts
