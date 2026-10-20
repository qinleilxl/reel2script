import hashlib
import json
import threading
import uuid
from datetime import timedelta
from sqlalchemy import select, update, or_
from app.config import settings
from app.db import session_factory
from app.errors import AppError
from app.models.tables import AnalysisRun, StageExecution, now

TERMINAL = {"ready_auto", "ready_with_issues", "ready", "failed", "cancelled", "blocked"}


class Lease:
    def __init__(self, run_id, factory=None):
        self.run_id = run_id
        self.owner = str(uuid.uuid4())
        self.factory = factory or session_factory()
        self.stop_event = threading.Event()
        self.lost = False

    def acquire(self):
        with self.factory() as db:
            result = db.execute(
                update(AnalysisRun)
                .where(
                    AnalysisRun.id == self.run_id,
                    AnalysisRun.state.not_in(TERMINAL),
                    or_(AnalysisRun.lease_expires_at.is_(None), AnalysisRun.lease_expires_at < now()),
                )
                .values(
                    lease_owner=self.owner,
                    lease_expires_at=now() + timedelta(seconds=settings().lease_seconds),
                )
            )
            db.commit()
            return result.rowcount == 1

    def check(self):
        if self.lost:
            raise AppError("LEASE_LOST", "任务租约已移交，停止当前执行", 409)
        with self.factory() as db:
            run = db.get(AnalysisRun, self.run_id)
            if not run or run.lease_owner != self.owner:
                raise AppError("LEASE_LOST", "任务租约已移交", 409)
            if run.cancel_requested_at:
                raise AppError("JOB_CANCELLED", "任务已取消；已发出的模型请求仍可能计费", 409)

    def renew(self):
        with self.factory() as db:
            result = db.execute(
                update(AnalysisRun)
                .where(AnalysisRun.id == self.run_id, AnalysisRun.lease_owner == self.owner)
                .values(lease_expires_at=now() + timedelta(seconds=settings().lease_seconds))
            )
            db.commit()
            if result.rowcount != 1:
                self.lost = True

    def heartbeat(self):
        while not self.stop_event.wait(max(1, settings().lease_seconds // 3)):
            try:
                self.renew()
            except Exception:
                self.lost = True
                break

    def start(self):
        self.thread = threading.Thread(target=self.heartbeat, daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=5)
        with self.factory() as db:
            db.execute(
                update(AnalysisRun)
                .where(AnalysisRun.id == self.run_id, AnalysisRun.lease_owner == self.owner)
                .values(lease_owner=None, lease_expires_at=None)
            )
            db.commit()


def input_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def stage(lease, key, inputs, function):
    """Persist checkpoint before/after side effects; ASR task id is committed immediately."""
    lease.check()
    fingerprint = input_hash(inputs)
    with lease.factory() as db:
        previous = db.scalar(
            select(StageExecution)
            .where(StageExecution.run_id == lease.run_id, StageExecution.stage_key == key)
            .order_by(StageExecution.attempt.desc())
        )
        if previous and previous.status == "completed" and previous.input_hash == fingerprint:
            return previous.result_json
        task_id = previous.provider_task_id if previous and previous.input_hash == fingerprint else None
        execution = StageExecution(
            run_id=lease.run_id,
            stage_key=key,
            attempt=(previous.attempt + 1 if previous else 1),
            input_hash=fingerprint,
            provider_task_id=task_id,
        )
        db.add(execution)
        run = db.get(AnalysisRun, lease.run_id)
        run.current_stage = key
        run.state = key.split(":")[0]
        db.commit()
        execution_id = execution.id

    def checkpoint(**values):
        lease.check()
        if values:
            with lease.factory() as db:
                execution = db.get(StageExecution, execution_id)
                for name, value in values.items():
                    setattr(execution, name, value)
                db.commit()

    try:
        result = function(task_id, checkpoint)
        lease.check()
        with lease.factory() as db:
            execution = db.get(StageExecution, execution_id)
            execution.result_json = result
            execution.status = "completed"
            execution.finished_at = now()
            db.commit()
        return result
    except Exception:
        with lease.factory() as db:
            execution = db.get(StageExecution, execution_id)
            execution.status = "failed"
            execution.finished_at = now()
            db.commit()
        raise
