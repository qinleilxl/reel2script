from datetime import timedelta
from conftest import sign_in, headers
from app.models import tables as t
from app.workers.runtime import Lease, stage


def test_duplicate_lease_and_checkpoint_resume(api):
    client, factory = api
    csrf = sign_in(client)
    p = client.post(
        "/api/v1/projects", json={"name": "恢复测试"}, headers=headers(csrf)
    ).json()["id"]
    ep = client.post(f"/api/v1/projects/{p}/episodes", json={"episode_no": 1}, headers=headers(csrf)).json()[
        "id"
    ]
    with factory() as db:
        run = t.AnalysisRun(episode_id=ep, owner_id="user-a")
        db.add(run)
        db.commit()
        run_id = run.id
    first = Lease(run_id, factory)
    assert first.acquire()
    assert not Lease(run_id, factory).acquire()
    calls = []
    assert stage(first, "test", {"input": 1}, lambda *args: calls.append(1) or {"result": "checkpoint"}) == {
        "result": "checkpoint"
    }
    assert stage(first, "test", {"input": 1}, lambda *args: calls.append(2) or {}) == {"result": "checkpoint"}
    assert calls == [1]
    # Simulate process death: no release. New worker can only take expired lease.
    with factory() as db:
        row = db.get(t.AnalysisRun, run_id)
        row.lease_expires_at = t.now() - timedelta(seconds=1)
        db.commit()
    next_worker = Lease(run_id, factory)
    assert next_worker.acquire()
    assert stage(
        next_worker,
        "test",
        {"input": 1},
        lambda *args: (_ for _ in ()).throw(AssertionError("must not rerun")),
    ) == {"result": "checkpoint"}
