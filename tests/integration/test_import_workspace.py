"""Order and confirmation contracts on isolated data, no AI/provider results in production."""

from copy import deepcopy
from sqlalchemy import select, func
from conftest import headers, sign_in
from app.models import tables as t
from app.schemas.script import Script


def setup(api, count=3):
    client, factory = api
    csrf = sign_in(client)
    project = client.post(
        "/api/v1/projects",
        json={"name": "素材编排隔离测试"},
        headers=headers(csrf),
    ).json()["id"]
    episodes = client.post(
        f"/api/v1/projects/{project}/episodes/batch",
        json={"items": [{"episode_no": i, "title": f"原始标题{i}"} for i in range(1, count + 1)]},
        headers=headers(csrf),
    ).json()
    return client, factory, csrf, project, episodes


def manifest(client, project):
    result = client.get(f"/api/v1/projects/{project}/import-manifest")
    assert result.status_code == 200, result.text
    return result.json()


def arrangement(current, episodes):
    return {
        "expected_token": current["order_token"],
        "items": [{"episode_id": e["id"], "title": "调整 " + e["title"]} for e in reversed(episodes)],
    }


def test_order_swap_is_atomic_and_updates_book_without_changing_snapshots(api):
    client, factory, csrf, project, episodes = setup(api)
    with factory() as db:
        original = {}
        for e in episodes:
            run = t.AnalysisRun(owner_id="user-a", episode_id=e["id"], state="ready")
            db.add(run)
            db.flush()
            source = Script(
                episode_id=e["id"],
                media_asset_id="synthetic-only",
                run_id=run.id,
                duration_ms=1000,
                characters=[],
                scenes=[],
                segments=[],
                evidence=[],
                review_issues=[],
            )
            version = t.ScriptVersion(
                id=source.version_id,
                episode_id=e["id"],
                created_by="user-a",
                source_run_id=run.id,
                label="synthetic human fixture",
                snapshot=source.model_dump(),
            )
            db.add(version)
            db.get(t.Episode, e["id"]).current_version_id = source.version_id
            original[e["id"]] = deepcopy(source.model_dump())
        db.commit()
    old = manifest(client, project)
    body = arrangement(old, episodes)
    path = f"/api/v1/projects/{project}/episode-order"
    first = client.patch(path, json=body, headers=headers(csrf, "atomic-order"))
    assert first.status_code == 200, first.text
    assert [e["id"] for e in first.json()["episodes"]] == [e["id"] for e in reversed(episodes)]
    assert [e["episode_no"] for e in first.json()["episodes"]] == [1, 2, 3]
    assert client.patch(path, json=body, headers=headers(csrf, "atomic-order")).json() == first.json()
    assert client.patch(path, json=body, headers=headers(csrf)).status_code == 409
    book = client.get(f"/api/v1/projects/{project}/screenplay-book").json()
    assert [e["episode_no"] for e in book["episodes"]] == [1, 2, 3]
    assert all("screenplay" not in e for e in book["episodes"])
    assert [
        client.get(f"/api/v1/episodes/{e['episode_id']}/screenplay").json()["title"] for e in book["episodes"]
    ] == ["第1集", "第2集", "第3集"]
    with factory() as db:
        for episode_id, snapshot in original.items():
            episode = db.get(t.Episode, episode_id)
            assert episode.current_version_id == snapshot["version_id"]
            assert db.get(t.ScriptVersion, episode.current_version_id).snapshot == snapshot
        assert db.scalar(select(func.count()).select_from(t.ModelUsage)) == 0


def test_complete_set_owner_and_stale_token_protection(api):
    client, _, csrf, project, episodes = setup(api)
    current = manifest(client, project)
    path = f"/api/v1/projects/{project}/episode-order"
    for items in [
        [{"episode_id": episodes[0]["id"], "title": "删漏"}],
        [{"episode_id": "foreign", "title": "越权"}] * 3,
    ]:
        assert (
            client.patch(
                path, json={"expected_token": current["order_token"], "items": items}, headers=headers(csrf)
            ).status_code
            == 422
        )
        assert manifest(client, project)["order_token"] == current["order_token"]
    other = sign_in(client, "b")
    assert client.get(f"/api/v1/projects/{project}/import-manifest").status_code == 404
    assert client.patch(path, json=arrangement(current, episodes), headers=headers(other)).status_code == 404


def test_reservation_is_idempotent_and_never_starts_generation(api):
    client, factory, csrf, project, episodes = setup(api, 1)
    before = manifest(client, project)
    body = {
        "expected_token": before["order_token"],
        "items": [{"client_id": "new-a", "title": "追加素材"}, {"client_id": "new-b", "title": "追加素材B"}],
    }
    path = f"/api/v1/projects/{project}/import-reservations"
    response = client.post(path, json=body, headers=headers(csrf, "reserve-unified"))
    assert response.status_code == 200, response.text
    assert len(response.json()["manifest"]["episodes"]) == 3
    assert client.post(path, json=body, headers=headers(csrf, "reserve-unified")).json() == response.json()
    assert client.post(path, json=body, headers=headers(csrf)).status_code == 409
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(t.AnalysisRun)) == 0
        assert db.scalar(select(func.count()).select_from(t.SeriesBatch)) == 0


def test_legacy_unknown_confirmation_recovers_by_original_key_without_reposting(api):
    client, factory, csrf, project, _ = setup(api, 1)
    current_manifest = manifest(client, project)
    with factory() as db:
        batch = t.SeriesBatch(project_id=project, owner_id="user-a", state="completed", items=[])
        db.add(batch)
        db.flush()
        recorded = {"batch": {"id": batch.id, "state": "completed"}, "manifest": current_manifest}
        db.add(
            t.Idempotency(
                owner_id="user-a",
                key="legacy-unknown-intent",
                request_hash="old-body-with-authorization-hash",
                response=recorded,
                status_code=200,
            )
        )
        db.commit()
    path = f"/api/v1/projects/{project}/import-confirmations/legacy-unknown-intent"
    recovered = client.get(path)
    assert recovered.status_code == 200 and recovered.json() == {"status": "completed", "result": recorded}
    assert client.get(path.replace("legacy-unknown-intent", "never-submitted")).json() == {
        "status": "not_submitted"
    }
    other = client.post("/api/v1/projects", json={"name": "另一个项目"}, headers=headers(csrf)).json()["id"]
    assert client.get(path.replace(project, other)).status_code == 404
    with factory() as db:
        assert (
            db.get(t.Idempotency, ("user-a", "legacy-unknown-intent")).request_hash
            == "old-body-with-authorization-hash"
        )
        assert db.scalar(select(func.count()).select_from(t.AnalysisRun)) == 0
        assert db.scalar(select(func.count()).select_from(t.Outbox)) == 0
        assert db.scalar(select(func.count()).select_from(t.SeriesBatch)) == 1
    sign_in(client, "b")
    assert client.get(path).status_code == 404


def test_running_jobs_block_reorder_even_during_terminal_lease_exit(api):
    client, factory, csrf, project, episodes = setup(api)
    before = manifest(client, project)
    body = arrangement(before, episodes)
    with factory() as db:
        run = t.AnalysisRun(
            owner_id="user-a",
            episode_id=episodes[0]["id"],
            kind="analyze",
            state="ready",
            lease_owner="still-exiting",
        )
        db.add(run)
        db.commit()
    response = client.patch(f"/api/v1/projects/{project}/episode-order", json=body, headers=headers(csrf))
    assert response.status_code == 409 and response.json()["error"]["code"] == "GENERATION_ORDER_LOCKED"
    assert manifest(client, project)["order_token"] == before["order_token"]


def test_confirmation_requires_uploads_then_atomically_orders_and_queues(api):
    client, factory, csrf, project, episodes = setup(api)
    before = manifest(client, project)
    body = {**arrangement(before, episodes), "quality": "balanced"}
    path = f"/api/v1/projects/{project}/import-confirmations"
    assert client.post(path, json=body, headers=headers(csrf)).status_code == 409
    with factory() as db:
        for e in episodes:
            asset = t.MediaAsset(
                owner_id="user-a",
                episode_id=e["id"],
                kind="source",
                r2_key="synthetic/" + e["id"],
                mime_type="video/mp4",
                size_bytes=1,
                status="pending",
            )
            db.add(asset)
            db.flush()
            db.get(t.Episode, e["id"]).source_media_asset_id = asset.id
        db.commit()
    response = client.post(path, json=body, headers=headers(csrf, "confirm-all"))
    assert response.status_code == 200, response.text
    assert [i["episode_id"] for i in response.json()["batch"]["items"]] == [
        e["id"] for e in reversed(episodes)
    ]
    assert client.post(path, json=body, headers=headers(csrf, "confirm-all")).json() == response.json()
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(t.SeriesBatch)) == 1
        # Scheduler owns admission; confirming itself cannot duplicate a model request.
        assert db.scalar(select(func.count()).select_from(t.ModelUsage)) == 0


def test_paused_legacy_batch_superseded_only_on_confirmation(api):
    client, factory, csrf, project, episodes = setup(api, 1)
    with factory() as db:
        asset = t.MediaAsset(
            owner_id="user-a",
            episode_id=episodes[0]["id"],
            kind="source",
            r2_key="synthetic-old",
            mime_type="video/mp4",
            size_bytes=1,
            status="ready",
        )
        db.add(asset)
        db.flush()
        db.get(t.Episode, episodes[0]["id"]).source_media_asset_id = asset.id
        old = t.SeriesBatch(
            owner_id="user-a",
            project_id=project,
            state="paused",
            items=[{"episode_id": episodes[0]["id"], "episode_no": 1, "title": "旧", "state": "queued"}],
        )
        db.add(old)
        db.commit()
        old_id = old.id
    current = manifest(client, project)
    response = client.post(
        f"/api/v1/projects/{project}/import-confirmations",
        json={**arrangement(current, episodes)},
        headers=headers(csrf),
    )
    assert response.status_code == 200, response.text
    with factory() as db:
        assert db.get(t.SeriesBatch, old_id).state == "cancelled"
        assert db.get(t.SeriesBatch, old_id).items[0]["state"] == "cancelled"


def test_completed_import_confirmation_is_immediate_and_needs_no_provider(api, monkeypatch):
    client, factory, csrf, project, episodes = setup(api, 1)
    with factory() as db:
        run = t.AnalysisRun(owner_id="user-a", episode_id=episodes[0]["id"], state="ready")
        db.add(run)
        db.flush()
        asset = t.MediaAsset(
            owner_id="user-a",
            episode_id=episodes[0]["id"],
            kind="source",
            r2_key="synthetic-skip-only",
            mime_type="video/mp4",
            size_bytes=1,
            status="ready",
        )
        db.add(asset)
        db.flush()
        script = Script(
            episode_id=episodes[0]["id"],
            media_asset_id=asset.id,
            run_id=run.id,
            duration_ms=1000,
            characters=[],
            scenes=[],
            segments=[],
            evidence=[],
            review_issues=[],
        )
        version = t.ScriptVersion(
            id=script.version_id,
            episode_id=episodes[0]["id"],
            created_by="system",
            source_run_id=run.id,
            label="synthetic only",
            snapshot=script.model_dump(),
        )
        db.add(version)
        episode = db.get(t.Episode, episodes[0]["id"])
        episode.source_media_asset_id = asset.id
        episode.current_version_id = version.id
        db.commit()

    def forbidden(*args, **kwargs):
        raise AssertionError("Keeping a finished screenplay must not initialize a provider")

    monkeypatch.setattr("app.api.series.QwenOmni", forbidden)
    before = manifest(client, project)
    response = client.post(
        f"/api/v1/projects/{project}/import-confirmations",
        json={**arrangement(before, episodes)},
        headers=headers(csrf),
    )
    assert response.status_code == 200, response.text
    assert response.json()["batch"]["state"] == "completed"
    assert response.json()["batch"]["items"][0]["state"] == "skipped"
