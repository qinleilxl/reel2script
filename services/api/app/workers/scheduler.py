import logging
import time
from datetime import timedelta
from sqlalchemy import select, text
from app.db import session_factory
from app.models.tables import AnalysisRun, Outbox, now
from app.workers.runtime import TERMINAL
from app.workers.tasks import execute

log = logging.getLogger(__name__)


def reconcile():
    with session_factory()() as db:
        if db.bind.dialect.name == "postgresql" and not db.scalar(
            text("SELECT pg_try_advisory_xact_lock(210019)")
        ):
            return
        stale = db.scalars(
            select(AnalysisRun)
            .where(AnalysisRun.state.not_in(TERMINAL), AnalysisRun.lease_expires_at < now())
            .with_for_update(skip_locked=True)
        ).all()
        for run in stale:
            run.lease_owner = None
            run.lease_expires_at = None
            run.state = "queued"
            outbox = db.scalar(select(Outbox).where(Outbox.run_id == run.id))
            if outbox:
                outbox.status, outbox.next_attempt_at = "pending", now()
        # A process can die after marking terminal but before its finally block releases the lease.
        for run in db.scalars(
            select(AnalysisRun)
            .where(
                AnalysisRun.state.in_(TERMINAL),
                AnalysisRun.lease_owner.is_not(None),
                AnalysisRun.lease_expires_at < now(),
            )
            .with_for_update(skip_locked=True)
        ):
            run.lease_owner, run.lease_expires_at = None, None
        from app.pipelines.series import advance_batches

        advance_batches(db)
        db.flush()
        items = db.scalars(
            select(Outbox)
            .where(Outbox.status == "pending", Outbox.next_attempt_at <= now())
            .with_for_update(skip_locked=True)
            .limit(20)
        ).all()
        for item in items:
            run = db.get(AnalysisRun, item.run_id)
            if run.state in TERMINAL:
                item.status = "done"
                continue
            try:
                execute.apply_async(
                    args=[item.run_id],
                    task_id=item.run_id,
                    priority=0 if run.kind in {"analyze", "range"} else 6,
                )
                item.status = "dispatched"
            except Exception as error:
                item.attempt_count += 1
                item.last_error = type(error).__name__
                item.next_attempt_at = now() + timedelta(seconds=min(300, 2 ** min(item.attempt_count, 8)))
        # Dispatched but never leased messages are safe to redeliver after a grace period.
        missing = db.scalars(
            select(Outbox)
            .join(AnalysisRun)
            .where(
                Outbox.status == "dispatched",
                AnalysisRun.state == "queued",
                AnalysisRun.lease_owner.is_(None),
                Outbox.next_attempt_at < now() - timedelta(minutes=2),
            )
        ).all()
        for item in missing:
            item.status, item.next_attempt_at = "pending", now()
        db.commit()
    # Do not hold ticket/replay locks while taking owner admission locks.
    from app.workers.maintenance import maintain
    from app.config import settings

    with session_factory()() as metadata_db:
        maintained = maintain(metadata_db, settings())
        metadata_db.commit()
    if any(maintained.values()):
        log.info("maintenance_completed counts=%s", maintained)


if __name__ == "__main__":
    while True:
        try:
            reconcile()
        except Exception as error:
            log.error("reconciler_failed type=%s", type(error).__name__)
        time.sleep(5)
