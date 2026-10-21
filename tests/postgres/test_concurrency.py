from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from sqlalchemy import select, func
from conftest import headers, sign_in
from test_editing import seed
from app.models import tables as t
from app.workers.runtime import Lease
from app.providers.budget import reserve
from app.config import Settings
from app.errors import AppError
from app.pipelines.preview import PreviewWriter
from app.pipelines.analysis import publish_result


def simultaneous(functions):
    barrier = Barrier(len(functions))

    def call(function):
        barrier.wait(timeout=10)
        return function()

    with ThreadPoolExecutor(max_workers=len(functions)) as pool:
        return list(pool.map(call, functions))


def test_two_windows_one_revision_and_same_key_replay(pgapi):
    client, factory = pgapi
    episode, script = seed(factory)
    csrf = sign_in(client)
    path = f"/api/v1/episodes/{episode}/segments/{script.segments[0].id}?response_mode=delta"

    def edit(key):
        return client.patch(
            path,
            json={"expected_revision": script.revision, "text": "并发合成编辑"},
            headers=headers(csrf, key),
        )

    responses = simultaneous([lambda: edit("window-a"), lambda: edit("window-b")])
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(r for r in responses if r.status_code == 200).json()
    body = {"expected_revision": winner["revision"], "text": "丢响应同键重放"}

    def replay():
        return client.patch(path, json=body, headers=headers(csrf, "lost-response"))

    responses = simultaneous([replay, replay])
    assert all(r.status_code == 200 for r in responses) and responses[0].json() == responses[1].json()
    with factory() as db:
        assert db.get(t.CurrentScript, script.version_id).revision == script.revision + 2
        assert (
            db.scalar(
                select(func.count()).select_from(t.Idempotency).where(t.Idempotency.key == "lost-response")
            )
            == 1
        )


def test_owner_quota_and_budget_reservation_are_atomic(pgapi):
    client, factory = pgapi
    episode, script = seed(factory)
    csrf = sign_in(client)
    with factory() as db:
        original = db.get(t.Episode, episode)
        original.source_media_asset_id = None
        other = t.Episode(project_id=original.project_id, episode_no=2, duration_ms=6000, state="ready")
        db.add(other)
        db.flush()
        ids = [episode, other.id]
        for eid in ids:
            asset = t.MediaAsset(
                owner_id="user-a",
                episode_id=eid,
                kind="source",
                r2_key="synthetic/" + eid,
                mime_type="video/mp4",
                size_bytes=1,
                status="ready",
            )
            db.add(asset)
            db.flush()
            db.get(t.Episode, eid).source_media_asset_id = asset.id
        db.commit()
    config = settings_for_api = __import__("app.config", fromlist=["settings"]).settings()
    old = config.max_parallel_jobs
    config.max_parallel_jobs = 1
    try:
        responses = simultaneous(
            [
                lambda: client.post(f"/api/v1/episodes/{ids[0]}/analyze", json={}, headers=headers(csrf)),
                lambda: client.post(f"/api/v1/episodes/{ids[1]}/analyze", json={}, headers=headers(csrf)),
            ]
        )
        assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]
    finally:
        settings_for_api.max_parallel_jobs = old
    with factory() as db:
        for run in db.scalars(select(t.AnalysisRun)):
            run.state = "ready"
        jobs = [t.AnalysisRun(owner_id="user-a", episode_id=eid, state="queued") for eid in ids]
        db.add_all(jobs)
        db.commit()
        job_ids = [j.id for j in jobs]
    leases = [Lease(j, factory) for j in job_ids]
    assert all(lease.acquire() for lease in leases)
    config = Settings(
        _env_file=None,
        model_budget_mode="enforce",
        omni_call_reservation_cny=1.5,
        owner_model_budget_cny=2,
        price_version="synthetic",
        model_unit_prices={"qwen3.8-omni-flash": {"seconds": 0.01}},
    )

    def admit(lease):
        try:
            return reserve(lease, "model", config)
        except AppError as error:
            return error.code

    results = simultaneous([lambda: admit(leases[0]), lambda: admit(leases[1])])
    assert results.count("BUDGET_EXCEEDED") == 1
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(t.ModelBudgetReservation)) == 1


def test_deleted_project_and_lost_lease_cannot_publish(pgapi):
    import pytest

    client, factory = pgapi
    episode, script = seed(factory)
    csrf = sign_in(client)
    with factory() as db:
        original = db.get(t.Episode, episode)
        project_id = original.project_id
        run = t.AnalysisRun(owner_id="user-a", episode_id=episode, state="queued")
        db.add(run)
        db.commit()
        run_id = run.id
    lease = Lease(run_id, factory)
    assert lease.acquire()
    writer = PreviewWriter(lease, {})
    assert client.delete("/api/v1/projects/" + project_id, headers=headers(csrf)).status_code == 200
    with pytest.raises(AppError):
        publish_result(lease, "user-a", project_id, episode, script, [])
    with pytest.raises(AppError):
        writer.state("late")
    with factory() as db:
        assert db.get(t.CurrentScript, script.version_id).revision == script.revision
        assert db.get(t.GenerationPreview, run_id) is None
        run = db.get(t.AnalysisRun, run_id)
        run.cancel_requested_at = None
        run.lease_owner = "replacement-worker"
        db.commit()
    with pytest.raises(AppError, match="LEASE_LOST"):
        writer.state("lost")


def test_delete_and_publication_race_cannot_resurrect_project(pgapi):
    client, factory = pgapi
    episode, script = seed(factory)
    csrf = sign_in(client)
    with factory() as db:
        project_id = db.get(t.Episode, episode).project_id
        run = t.AnalysisRun(owner_id="user-a", episode_id=episode, state="queued")
        db.add(run)
        db.commit()
        run_id = run.id
    lease = Lease(run_id, factory)
    assert lease.acquire()

    def publish():
        try:
            publish_result(lease, "user-a", project_id, episode, script, [])
            return "published-before-delete"
        except AppError as error:
            return error.code

    results = simultaneous(
        [publish, lambda: client.delete("/api/v1/projects/" + project_id, headers=headers(csrf)).status_code]
    )
    assert results[1] == 200 and results[0] in [
        "published-before-delete",
        "LEASE_LOST",
        "NOT_FOUND",
        "JOB_CANCELLED",
    ]
    assert client.get("/api/v1/projects/" + project_id).status_code == 404
    with factory() as db:
        assert db.get(t.Project, project_id).deleted_at
        assert db.get(t.CurrentScript, script.version_id).revision in {script.revision, script.revision + 1}


def test_expired_untransferred_lease_cannot_reserve_or_publish(pgapi):
    from datetime import timedelta
    import pytest

    _, factory = pgapi
    episode, script = seed(factory)
    with factory() as db:
        project = db.get(t.Episode, episode).project_id
        run = t.AnalysisRun(owner_id="user-a", episode_id=episode, state="queued")
        db.add(run)
        db.commit()
        run_id = run.id
    lease = Lease(run_id, factory)
    assert lease.acquire()
    with factory() as db:
        db.get(t.AnalysisRun, run_id).lease_expires_at = t.now() - timedelta(seconds=1)
        db.commit()
    for operation in [
        lambda: reserve(lease, "model", Settings(_env_file=None)),
        lambda: publish_result(lease, "user-a", project, episode, script, []),
        lambda: PreviewWriter(lease, {}).state("late"),
    ]:
        with pytest.raises(AppError, match="LEASE_LOST"):
            operation()


def test_cancellation_while_waiting_for_owner_lock_refreshes_cached_run(pgapi):
    from threading import Event, current_thread, main_thread
    from sqlalchemy import event

    _, factory = pgapi
    episode, _ = seed(factory)
    with factory() as db:
        run = t.AnalysisRun(owner_id="user-a", episode_id=episode, state="queued")
        db.add(run)
        db.commit()
        run_id = run.id
    lease = Lease(run_id, factory)
    assert lease.acquire()
    waiting = Event()
    engine = factory.kw["bind"]

    def before_execute(connection, cursor, statement, parameters, context, many):
        if current_thread() is not main_thread() and "FROM users" in statement and "FOR NO KEY UPDATE" in statement:
            waiting.set()

    def admit():
        try:
            reserve(lease, "model", Settings(_env_file=None))
            return "unexpected-request-admitted"
        except AppError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=1) as pool:
        with factory() as guard:
            guard.scalar(select(t.User).where(t.User.id == "user-a").with_for_update(key_share=True))
            event.listen(engine, "before_cursor_execute", before_execute)
            try:
                future = pool.submit(admit)
                assert waiting.wait(timeout=5)
                guard.get(t.AnalysisRun, run_id).cancel_requested_at = t.now()
                guard.commit()
                assert future.result(timeout=5) == "LEASE_LOST"
            finally:
                guard.rollback()
                event.remove(engine, "before_cursor_execute", before_execute)
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(t.ModelBudgetReservation)) == 0
