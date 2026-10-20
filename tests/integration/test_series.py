"""Isolated queue/ownership/version contracts; fixtures never claim real recognition."""

from sqlalchemy import select, func
from conftest import sign_in, headers
from app.models import tables as t
from app.pipelines.series import advance_batches, batch_context


def seed(api, count=5):
    client, factory = api
    csrf = sign_in(client)
    project = client.post(
        "/api/v1/projects",
        json={"name": "整部队列测试"},
        headers=headers(csrf),
    ).json()["id"]
    episodes = client.post(
        f"/api/v1/projects/{project}/episodes/batch",
        json={"items": [{"episode_no": n} for n in range(1, count + 1)]},
        headers=headers(csrf),
    ).json()
    with factory() as db:
        for e in episodes:
            asset = t.MediaAsset(
                owner_id="user-a",
                episode_id=e["id"],
                kind="source",
                r2_key="fixture/" + e["id"],
                mime_type="video/mp4",
                size_bytes=1,
                status="ready",
            )
            db.add(asset)
            db.flush()
            episode = db.get(t.Episode, e["id"])
            episode.source_media_asset_id = asset.id
            episode.duration_ms = 10000
            episode.state = "ready"
        db.commit()
    return client, factory, csrf, project, episodes


def create(client, csrf, project, episodes, key="batch"):
    return client.post(
        f"/api/v1/projects/{project}/generation-batches",
        json={"episode_ids": [e["id"] for e in reversed(episodes)]},
        headers=headers(csrf, key),
    )


def test_durable_batch_sorted_idempotent_owner_scoped(api):
    client, factory, csrf, project, episodes = seed(api)
    result = create(client, csrf, project, episodes)
    assert result.status_code == 200, result.text
    assert [i["episode_no"] for i in result.json()["items"]] == list(range(1, 6))
    assert create(client, csrf, project, episodes).json() == result.json()
    assert create(client, csrf, project, episodes, "different").status_code == 409
    bad = create(client, csrf, project, [*episodes, {"id": "other-owner"}], "bad")
    assert bad.status_code == 404
    sign_in(client, "b")
    assert client.get(f"/api/v1/projects/{project}/generation-batches").status_code == 404
    assert client.get(f"/api/v1/projects/{project}/screenplay-book").status_code == 404
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(t.SeriesBatch)) == 1


def test_bootstrap_real_stage_before_bounded_fanout_and_no_duplicate_jobs(api):
    client, factory, csrf, project, episodes = seed(api)
    result = create(client, csrf, project, episodes).json()
    with factory() as db:
        # Preparation queue must not consume model admission slots.
        db.add_all([t.AnalysisRun(owner_id="user-a", episode_id=e["id"], kind="prepare") for e in episodes])
        db.commit()
        advance_batches(db)
        db.commit()
        jobs = db.scalars(select(t.AnalysisRun).where(t.AnalysisRun.kind == "analyze")).all()
        assert len(jobs) == 1 and jobs[0].episode_id == episodes[0]["id"]
        assert jobs[0].config_json["reasoning_effort"] == "low"
        db.add(
            t.StageExecution(
                run_id=jobs[0].id,
                stage_key="analyzing_omni:0",
                status="completed",
                input_hash="fixture",
                result_json={
                    "data": {"characters": [{"id": "known", "name": "陈老师", "description": "深色长袍"}]}
                },
            )
        )
        db.commit()
        advance_batches(db)
        db.commit()
        jobs = db.scalars(select(t.AnalysisRun).where(t.AnalysisRun.kind == "analyze")).all()
        assert len(jobs) == 3
        assert all(
            j.config_json["project_context"]["characters"][0]["name"] == "陈老师"
            for j in jobs
            if j.episode_id != episodes[0]["id"]
        )
        assert all(
            j.config_json["project_context"]["draft_cast_sources"]
            for j in jobs
            if j.episode_id != episodes[0]["id"]
        )
        advance_batches(db)
        db.commit()
        assert db.scalar(select(func.count()).select_from(t.Outbox)) == 3
        first = next(j for j in jobs if j.episode_id == episodes[0]["id"])
        first.state = "failed"
        first.error_json = {"message": "真实失败不得自动重发"}
        db.commit()
        advance_batches(db)
        db.commit()
        batch = db.get(t.SeriesBatch, result["id"])
        assert batch.items[0]["state"] == "failed"
        assert db.get(t.AnalysisRun, first.id).state == "failed"
        assert (
            db.scalar(select(func.count()).select_from(t.AnalysisRun).where(t.AnalysisRun.kind == "analyze"))
            == 3
        )


def test_pause_cancel_and_explicit_retry_reuses_checkpoints(api):
    client, factory, csrf, project, episodes = seed(api, 1)
    batch = create(client, csrf, project, episodes).json()
    root = f"/api/v1/projects/{project}/generation-batches/{batch['id']}"
    assert client.post(root + "/pause", headers=headers(csrf)).json()["state"] == "paused"
    with factory() as db:
        advance_batches(db)
        db.commit()
        assert db.scalar(select(func.count()).select_from(t.AnalysisRun)) == 0
    assert client.post(root + "/resume", headers=headers(csrf)).status_code == 200
    with factory() as db:
        advance_batches(db)
        db.commit()
        run = db.scalar(select(t.AnalysisRun))
        run_id = run.id
        run.state = "failed"
        db.commit()
        advance_batches(db)
        db.commit()
        assert db.get(t.SeriesBatch, batch["id"]).state == "completed_with_errors"
    assert client.post(root + "/retry", headers=headers(csrf)).status_code == 200
    with factory() as db:
        advance_batches(db)
        db.commit()
        assert db.get(t.SeriesBatch, batch["id"]).items[0]["job_id"] == run_id
        assert db.scalar(select(func.count()).select_from(t.AnalysisRun)) == 1
    assert client.post(root + "/cancel", headers=headers(csrf)).json()["state"] == "cancelled"
    with factory() as db:
        assert db.get(t.AnalysisRun, run_id).state == "cancelled"
        assert db.get(t.AnalysisRun, run_id).cancel_requested_at


def test_context_excludes_future_failed_and_other_projects(api):
    _, factory, _, project, episodes = seed(api, 3)
    with factory() as db:
        for number, name, state in [
            (1, "前文人物", "analyzing_omni"),
            (3, "未来角色", "ready"),
            (1, "失败角色", "failed"),
        ]:
            run = t.AnalysisRun(
                owner_id="user-a", episode_id=episodes[number - 1]["id"], kind="analyze", state=state
            )
            db.add(run)
            db.flush()
            db.add(
                t.StageExecution(
                    run_id=run.id,
                    stage_key="analyzing_omni:0",
                    status="completed",
                    input_hash="fixture",
                    result_json={"data": {"characters": [{"id": name, "name": name}]}},
                )
            )
        db.commit()
        context = batch_context(db, db.get(t.Episode, episodes[1]["id"]), "user-a")
        assert [c["name"] for c in context["characters"]] == ["前文人物"]


def test_export_rejects_missing_current_and_foreign_episodes(api):
    client, _, csrf, project, episodes = seed(api, 2)
    path = f"/api/v1/projects/{project}/exports"
    assert (
        client.post(
            path, json={"format": "docx", "episode_ids": [episodes[0]["id"]]}, headers=headers(csrf)
        ).status_code
        == 409
    )
    assert (
        client.post(
            path,
            json={"format": "docx", "episode_ids": ["foreign-episode"]},
            headers=headers(csrf),
        ).status_code
        == 404
    )


def test_early_cast_ids_match_publication_and_are_project_scoped():
    from app.pipelines.series import extend_cast
    from app.pipelines.context import contextualize
    from app.pipelines.normalize import merge_drafts
    from app.schemas.script import Draft

    person = {"id": "c1", "name": "测试人物", "aliases": []}
    context = extend_cast({}, [person], "project-a", "run-a")
    stable = context["characters"][0]["id"]
    assert stable != "c1" and len(stable) == 36
    assert extend_cast({}, [person], "project-b", "run-a")["characters"][0]["id"] != stable
    draft = Draft(characters=[person], scenes=[], segments=[])
    published = contextualize(merge_drafts([(contextualize(draft, context), 0)], 10000), context)
    assert published.characters[0].id == stable
    # A published/human canonical identity remains authoritative over raw draft IDs.
    canonical = {"characters": [{"id": "human-id", "name": "测试人物", "aliases": []}]}
    assert extend_cast(canonical, [person], "project-a", "run-a")["characters"][0]["id"] == "human-id"


def test_large_book_docx_pins_all_versions_without_exceeding_core_property_limit(tmp_path):
    from pathlib import Path
    from docx import Document
    from app.schemas.script import Script
    from app.exporters.documents import export_book
    import json

    source = (
        json.loads(Path("tests/fixtures/script.synthetic.json").read_text())
        if Path("tests/fixtures/script.synthetic.json").exists()
        else None
    )
    if source is None:
        # Empty valid scripts exercise the real 200-episode document writer, no recognition fixture.
        source = {
            "episode_id": "synthetic",
            "media_asset_id": "synthetic",
            "run_id": "synthetic",
            "version_id": "00000000-0000-4000-8000-000000000001",
            "duration_ms": 1000,
            "characters": [],
            "scenes": [],
            "segments": [],
            "evidence": [],
            "review_issues": [],
        }
    script = Script.model_validate(source)
    entries = [
        (n, script.model_copy(update={"version_id": f"00000000-0000-4000-8000-{n:012d}"}))
        for n in range(1, 201)
    ]
    path = tmp_path / "whole.docx"
    export_book(entries, path, "docx", "整部导出测试")
    document = Document(path)
    titles = [p.text for p in document.paragraphs if p.style.name == "Title"]
    assert len(titles) == 200 and titles[0] == "第1集" and titles[-1] == "第200集"
    assert document.core_properties.identifier.startswith("sha256:")
