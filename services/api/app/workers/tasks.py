import logging
import traceback
from pathlib import Path
from celery import Celery
from app.config import settings
from app.db import session_factory
from app.errors import AppError
from app.models.tables import AnalysisRun, Outbox, now
from sqlalchemy import select
from datetime import timedelta
from app.workers.runtime import Lease

celery = Celery("reel2script", broker=settings().redis_url)
celery.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    broker_connection_retry_on_startup=True,
)
log = logging.getLogger(__name__)


@celery.task(name="reel2script.execute")
def execute(run_id):
    lease = Lease(run_id)
    if not lease.acquire():
        return {"duplicate_or_terminal": True}
    lease.start()
    try:
        from app.pipelines.runner import run_pipeline

        run_pipeline(lease)
    except Exception as error:
        code = error.code if isinstance(error, AppError) else "PIPELINE_FAILED"
        log.error("pipeline_failed run_id=%s code=%s type=%s", run_id, code, type(error).__name__)
        log.error(
            "pipeline_frames=%s",
            [(Path(f.filename).name, f.lineno, f.name) for f in traceback.extract_tb(error.__traceback__)],
        )
        if code != "LEASE_LOST":
            with session_factory()() as db:
                run = db.get(AnalysisRun, run_id)
                if run and run.lease_owner == lease.owner:
                    waiting_cleanup = run.kind == "cleanup" and code == "DELETION_WAITING_FOR_WORKER"
                    run.state = (
                        "queued" if waiting_cleanup else "cancelled" if code == "JOB_CANCELLED" else "failed"
                    )
                    if waiting_cleanup:
                        outbox = db.scalar(select(Outbox).where(Outbox.run_id == run.id))
                        outbox.status, outbox.next_attempt_at = "pending", now() + timedelta(seconds=5)
                    run.error_json = {
                        "code": code,
                        "message": error.message
                        if isinstance(error, AppError)
                        else "处理失败，请检查运行记录并重试",
                        "retryable": True,
                    }
                    if run.kind == "export" and run.config_json.get("export_id"):
                        from app.models.tables import Export

                        record = db.get(Export, run.config_json["export_id"])
                        if record:
                            record.state = "failed"
                    db.commit()
    finally:
        lease.close()
