"""Current product contracts on isolated data; never invoke providers or private R2."""

from sqlalchemy import select, func
from conftest import sign_in, headers
from app.models import tables as t
from app.pipelines.persistence import publish, current_script
from test_editing import seed


def test_name_only_creation_and_no_authorization_contract(api):
    client, _ = api
    csrf = sign_in(client)
    response = client.post("/api/v1/projects", json={"name": "只填名称"}, headers=headers(csrf))
    assert response.status_code == 201, response.text
    assert response.json()["description"] == "" and "authorized_use_scope" not in response.json()
    assert client.post("/api/v1/projects", json={"name": "   "}, headers=headers(csrf)).status_code == 422
    schema = client.get("/openapi.json").json()["components"]["schemas"]
    for name in ["UploadInput", "ImportInput", "BatchInput", "ConfirmImports"]:
        assert "authorized" not in schema[name]["properties"]


def test_overview_resumes_unreviewed_episode_beyond_preview_and_lists_real_role_updates(api):
    client, factory = api
    episode_id, script = seed(factory)
    csrf = sign_in(client)
    with factory() as db:
        first = db.get(t.Episode, episode_id)
        project_id = first.project_id
        first.review_completed_at = t.now()
        for number in range(2, 7):
            episode = t.Episode(project_id=project_id, episode_no=number)
            db.add(episode)
            db.flush()
            if number == 6:
                copied = script.model_copy(deep=True)
                copied.episode_id = episode.id
                publish(db, episode, copied)
                resume_id = episode.id
        db.commit()
    created = client.post(
        f"/api/v1/projects/{project_id}/characters", json={"name": "手工新建角色"}, headers=headers(csrf)
    )
    assert created.status_code == 201, created.text
    overview = client.get(f"/api/v1/projects/{project_id}/overview").json()
    assert len(overview["episodes"]) == 5
    assert overview["resume_episode_id"] == resume_id
    role_event = next(item for item in overview["activity"] if item["type"] == "role")
    assert role_event["title"] == "手工新建角色" and role_event["episode_id"] is None
    assert role_event["at"].removesuffix("+00:00") == created.json()["updated_at"].removesuffix("+00:00")
    assert len(overview["activity"]) <= 5
    sign_in(client, "b")
    assert client.get(f"/api/v1/projects/{project_id}/overview").status_code == 404


def test_summary_counts_current_only_and_keeps_latest_failure(api):
    client, factory = api
    episode_id, script = seed(factory)
    csrf = sign_in(client)
    with factory() as db:
        episode = db.get(t.Episode, episode_id)
        project_id = episode.project_id
        db.add(
            t.ScriptVersion(
                episode_id=episode_id,
                created_by="system",
                source_run_id=script.run_id,
                label="unused legacy candidate",
                snapshot=script.model_dump(),
            )
        )
        db.add(
            t.AnalysisRun(
                owner_id="user-a",
                episode_id=episode_id,
                kind="analyze",
                state="failed",
                error_json={"code": "SYNTHETIC_FAILURE", "message": "隔离测试失败"},
            )
        )
        db.commit()
    summary = client.get("/api/v1/project-summaries").json()
    assert summary["stats"] == {"total": 1, "processing": 0, "review": 1, "completed": 0}
    item = summary["items"][0]
    assert item["generated_count"] == 1 and item["dialogue_count"] == 1
    episodes = client.get(f"/api/v1/projects/{project_id}/episode-summaries").json()
    assert episodes["items"][0]["status_label"] == "剧本可用 · 本次生成失败"
    assert episodes["items"][0]["latest_generation"]["error"]["code"] == "SYNTHETIC_FAILURE"
    assert "snapshot" not in str(summary) and "segments" not in episodes["items"][0]
    assert (
        client.post(
            f"/api/v1/episodes/{episode_id}/review-completion",
            json={"expected_revision": script.revision},
            headers=headers(csrf),
        ).status_code
        == 200
    )
    assert client.get("/api/v1/project-summaries").json()["stats"]["completed"] == 1
    sign_in(client, "b")
    assert not client.get("/api/v1/project-summaries").json()["items"]
    assert client.get(f"/api/v1/projects/{project_id}/episode-summaries").status_code == 404


def test_role_create_rename_and_merge_update_all_current_references(api):
    client, factory = api
    episode_id, script = seed(factory)
    csrf = sign_in(client)
    with factory() as db:
        episode = db.get(t.Episode, episode_id)
        project_id = episode.project_id
        second = t.Episode(project_id=project_id, episode_no=2, duration_ms=6000)
        db.add(second)
        db.flush()
        second_script = script.model_copy(deep=True)
        second_script.episode_id = second.id
        publish(db, second, second_script)
        db.commit()
        second_id = second.id
    roles = client.get(f"/api/v1/projects/{project_id}/characters").json()["items"]
    first = next(c for c in roles if c["id"] == script.characters[0].id)
    patch = {
        "name": "全剧新姓名",
        "aliases": ["旧称"],
        "description": "人工资料",
        "status": "confirmed",
        "expected_revision": first["revision"],
    }
    response = client.patch(
        f"/api/v1/projects/{project_id}/characters/{first['id']}", json=patch, headers=headers(csrf)
    )
    assert response.status_code == 200, response.text
    for target in [episode_id, second_id]:
        text = client.get(f"/api/v1/episodes/{target}/screenplay").json()["text"]
        assert "全剧新姓名：" in text and "测试人物：" not in text
    created = client.post(
        f"/api/v1/projects/{project_id}/characters", json={"name": "保留角色"}, headers=headers(csrf)
    )
    assert created.status_code == 201, created.text
    target_id = created.json()["id"]
    body = {"target_id": target_id, "source_ids": [first["id"]]}
    preview = client.post(
        f"/api/v1/projects/{project_id}/character-merges/preview", json=body, headers=headers(csrf)
    )
    assert preview.json()["dialogue_count"] == 2 and len(preview.json()["episodes"]) == 2
    merged = client.post(
        f"/api/v1/projects/{project_id}/character-merges",
        json={**body, "preview_token": preview.json()["preview_token"]},
        headers=headers(csrf),
    )
    assert merged.status_code == 200, merged.text
    for target in [episode_id, second_id]:
        current = client.get(f"/api/v1/episodes/{target}/current-script").json()
        assert current["segments"][0]["character_id"] == target_id
        assert all(c["id"] != first["id"] for c in current["characters"])
    # An old generation context cannot revive the merged identity at publication.
    with factory() as db:
        publish(db, db.get(t.Episode, episode_id), script)
        db.commit()
        assert current_script(db, db.get(t.Episode, episode_id)).segments[0].character_id == target_id
    sign_in(client, "b")
    assert client.get(f"/api/v1/projects/{project_id}/characters").status_code == 404


def test_partial_export_preview_and_frozen_input_token(api):
    client, factory = api
    episode_id, script = seed(factory)
    csrf = sign_in(client)
    with factory() as db:
        project_id = db.get(t.Episode, episode_id).project_id
        missing = t.Episode(project_id=project_id, episode_no=2)
        db.add(missing)
        db.commit()
        missing_id = missing.id
    path = f"/api/v1/projects/{project_id}/exports"
    body = {"episode_ids": [episode_id, missing_id], "format": "docx"}
    preview = client.post(path + "/preview", json=body, headers=headers(csrf)).json()
    assert preview["available_count"] == 1 and preview["missing"][0]["episode_id"] == missing_id
    assert client.post(path, json=body, headers=headers(csrf)).status_code == 409
    selected = {"episode_ids": [episode_id], "format": "txt"}
    preview = client.post(path + "/preview", json=selected, headers=headers(csrf)).json()
    result = client.post(
        path, json={**selected, "preview_token": preview["input_token"]}, headers=headers(csrf)
    )
    assert result.status_code == 200, result.text
    client.patch(
        f"/api/v1/episodes/{episode_id}/segments/{script.segments[0].id}",
        json={"expected_revision": script.revision, "text": "预览后发生修改"},
        headers=headers(csrf),
    )
    assert (
        client.post(
            path, json={**selected, "preview_token": preview["input_token"]}, headers=headers(csrf)
        ).status_code
        == 409
    )
    with factory() as db:
        assert (
            db.get(t.Export, result.json()["export_id"]).input_json["episodes"][0]["script"]["segments"][0][
                "text"
            ]
            != "预览后发生修改"
        )


def test_200_episode_summary_pagination_and_lazy_book(api):
    client, factory = api
    csrf = sign_in(client)
    project_id = client.post("/api/v1/projects", json={"name": "200集摘要"}, headers=headers(csrf)).json()[
        "id"
    ]
    with factory() as db:
        db.add_all([t.Episode(project_id=project_id, episode_no=n, title=f"标题{n}") for n in range(1, 201)])
        db.commit()
    page = client.get(f"/api/v1/projects/{project_id}/episode-summaries?page=2&page_size=20").json()
    assert page["total"] == 200 and len(page["items"]) == 20
    assert [e["episode_no"] for e in page["items"]] == list(range(21, 41))
    book = client.get(f"/api/v1/projects/{project_id}/screenplay-book").json()
    assert len(book["episodes"]) == 200 and all("screenplay" not in e for e in book["episodes"])


def test_single_episode_delete_revokes_access_without_deleting_shared_roles(api):
    client, factory = api
    episode_id, script = seed(factory)
    csrf = sign_in(client)
    with factory() as db:
        project_id = db.get(t.Episode, episode_id).project_id
    response = client.delete(f"/api/v1/episodes/{episode_id}", headers=headers(csrf))
    assert response.status_code == 200, response.text
    assert client.get(f"/api/v1/episodes/{episode_id}/current-script").status_code == 404
    assert not client.get(f"/api/v1/projects/{project_id}/episode-summaries").json()["items"]
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(t.Character)) == len(script.characters)
        assert db.get(t.AnalysisRun, response.json()["job_id"]).kind == "cleanup"
