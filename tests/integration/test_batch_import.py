"""Isolated protocol fixtures; no AI/provider recognition results."""

from datetime import timedelta
from sqlalchemy import select, func
from conftest import sign_in, headers
from app.models.tables import Episode, UploadSession, AnalysisRun, MediaAsset, now


def setup_project(api):
    client, factory = api
    csrf = sign_in(client)
    project = client.post(
        "/api/v1/projects",
        json={"name": "批量协议测试"},
        headers=headers(csrf),
    ).json()["id"]
    return client, factory, csrf, project


def test_batch_atomic_quota_duplicates_and_idempotent_replay(api):
    client, _, csrf, project = setup_project(api)
    path = f"/api/v1/projects/{project}/episodes/batch"
    limit = client.get(f"/api/v1/projects/{project}/import-options").json()
    assert limit["max_episodes"] == 200
    assert limit["content_types"][".mov"] == "video/quicktime"
    for items in [
        [],
        [{"episode_no": 0}],
        [{"episode_no": 1}, {"episode_no": 1}],
        [{"episode_no": n} for n in range(1, limit["max_episodes"] + 2)],
    ]:
        assert client.post(path, json={"items": items}, headers=headers(csrf)).status_code in [409, 422]
        assert client.get(f"/api/v1/projects/{project}/episodes").json() == []
    body = {"items": [{"episode_no": 2, "title": "第二集"}, {"episode_no": 1, "title": "第一集"}]}
    first = client.post(path, json=body, headers=headers(csrf, "reserve-batch"))
    assert first.status_code == 201, first.text
    replay = client.post(path, json=body, headers=headers(csrf, "reserve-batch"))
    assert replay.json() == first.json()
    assert [e["episode_no"] for e in first.json()] == [2, 1]
    assert len(client.get(f"/api/v1/projects/{project}/episodes").json()) == 2
    # A conflict at the end must not leave the earlier new episode behind.
    assert (
        client.post(
            path, json={"items": [{"episode_no": 3}, {"episode_no": 1}]}, headers=headers(csrf)
        ).status_code
        == 409
    )
    assert len(client.get(f"/api/v1/projects/{project}/episodes").json()) == 2
    other = {"items": [{"episode_no": 4}]}
    assert client.post(path, json=other, headers=headers(csrf, "reserve-batch")).status_code == 409


def test_batch_explicit_empty_reuse_and_owner_isolation(api):
    client, factory, csrf, project = setup_project(api)
    path = f"/api/v1/projects/{project}/episodes/batch"
    existing = client.post(
        f"/api/v1/projects/{project}/episodes",
        json={"episode_no": 1, "title": "保留标题"},
        headers=headers(csrf),
    ).json()
    body = {
        "items": [{"episode_no": 1, "episode_id": existing["id"], "title": "不能覆盖"}, {"episode_no": 2}]
    }
    result = client.post(path, json=body, headers=headers(csrf))
    assert result.status_code == 201, result.text
    assert result.json()[0]["id"] == existing["id"]
    assert result.json()[0]["title"] == "保留标题"
    with factory() as db:
        db.get(Episode, existing["id"]).source_media_asset_id = "existing-source-fixture"
        db.commit()
    assert (
        client.post(
            path, json={"items": [{"episode_no": 3}, body["items"][0]]}, headers=headers(csrf)
        ).status_code
        == 409
    )
    assert len(client.get(f"/api/v1/projects/{project}/episodes").json()) == 2
    csrf_b = sign_in(client, "b")
    assert client.get(f"/api/v1/projects/{project}/import-options").status_code == 404
    assert client.post(path, json={"items": [{"episode_no": 3}]}, headers=headers(csrf_b)).status_code == 404


def test_batch_cannot_reuse_an_upload_in_progress(api):
    client, factory, csrf, project = setup_project(api)
    episode = client.post(
        f"/api/v1/projects/{project}/episodes", json={"episode_no": 1}, headers=headers(csrf)
    ).json()
    with factory() as db:
        db.add(
            UploadSession(
                owner_id="user-a",
                episode_id=episode["id"],
                r2_key="fixture-pending",
                expected_bytes=10,
                content_type="video/mp4",
                expires_at=now() + timedelta(hours=1),
            )
        )
        db.commit()
    result = client.post(
        f"/api/v1/projects/{project}/episodes/batch",
        json={"items": [{"episode_no": 2}, {"episode_no": 1, "episode_id": episode["id"]}]},
        headers=headers(csrf),
    )
    assert result.status_code == 409
    assert len(client.get(f"/api/v1/projects/{project}/episodes").json()) == 1


def test_completed_upload_recovery_returns_original_job_and_never_requeues(api):
    client, factory, csrf, project = setup_project(api)
    episode = client.post(
        f"/api/v1/projects/{project}/episodes", json={"episode_no": 1}, headers=headers(csrf)
    ).json()
    with factory() as db:
        asset = MediaAsset(
            owner_id="user-a",
            episode_id=episode["id"],
            kind="source",
            r2_key="fixture-completed",
            mime_type="video/mp4",
            size_bytes=10,
        )
        db.add(asset)
        db.flush()
        db.get(Episode, episode["id"]).source_media_asset_id = asset.id
        db.get(Episode, episode["id"]).state = "ready"
        run = AnalysisRun(
            owner_id="user-a",
            episode_id=episode["id"],
            kind="prepare",
            state="ready",
            config_json={"asset_id": asset.id},
        )
        upload = UploadSession(
            owner_id="user-a",
            episode_id=episode["id"],
            r2_key=asset.r2_key,
            expected_bytes=10,
            content_type="video/mp4",
            status="completed",
            asset_id=asset.id,
            expires_at=now() - timedelta(hours=1),
        )
        db.add_all([run, upload])
        db.commit()
        upload_id, run_id = upload.id, run.id
    response = client.get(f"/api/v1/uploads/{upload_id}")
    assert response.status_code == 200
    assert response.json()["status"] == "completed" and response.json()["job_id"] == run_id
    assert (
        client.post(
            f"/api/v1/uploads/{upload_id}/complete", json={"parts": []}, headers=headers(csrf)
        ).json()["job_id"]
        == run_id
    )
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(AnalysisRun)) == 1
    sign_in(client, "b")
    assert client.get(f"/api/v1/uploads/{upload_id}").status_code == 404


def test_expired_pending_upload_is_explicitly_restartable(api):
    client, factory, csrf, project = setup_project(api)
    episode = client.post(
        f"/api/v1/projects/{project}/episodes", json={"episode_no": 1}, headers=headers(csrf)
    ).json()
    with factory() as db:
        upload = UploadSession(
            owner_id="user-a",
            episode_id=episode["id"],
            r2_key="fixture-expired",
            expected_bytes=10,
            content_type="video/mp4",
            expires_at=now() - timedelta(hours=1),
        )
        db.add(upload)
        db.commit()
        upload_id = upload.id
    response = client.get(f"/api/v1/uploads/{upload_id}")
    assert response.status_code == 410 and response.json()["error"]["code"] == "UPLOAD_EXPIRED"
    completed = client.post(
        f"/api/v1/uploads/{upload_id}/complete", json={"parts": []}, headers=headers(csrf)
    )
    assert completed.status_code == 410 and completed.json()["error"]["code"] == "UPLOAD_EXPIRED"


def test_database_auth_wait_does_not_block_other_http_requests(api, monkeypatch):
    """A waiting DB connection/row lock must not occupy the ASGI event loop."""
    from concurrent.futures import ThreadPoolExecutor
    import threading
    import app.main as main

    client, _ = api
    sign_in(client)
    started, release = threading.Event(), threading.Event()
    authenticate = main.authenticate

    def waiting_authenticate(db, token):
        started.set()
        assert release.wait(timeout=5), "database wait blocked the event loop"
        return authenticate(db, token)

    monkeypatch.setattr(main, "authenticate", waiting_authenticate)
    with ThreadPoolExecutor(max_workers=2) as executor:
        pending = executor.submit(client.get, "/api/v1/projects")
        assert started.wait(timeout=2)
        try:
            health = executor.submit(client.get, "/health/live")
            assert health.result(timeout=2).status_code == 200
        finally:
            release.set()
        assert pending.result(timeout=3).status_code == 200
