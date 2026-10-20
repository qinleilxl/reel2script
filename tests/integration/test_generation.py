"""Isolated persisted synthetic previews, never returned by a real provider."""

from sqlalchemy import select
import pytest
from conftest import sign_in, headers
from app.models import tables as t
from app.pipelines.context import project_context
from app.pipelines.preview import PreviewWriter
from app.workers.runtime import Lease
from app.errors import AppError


def setup(api):
    client, factory = api
    csrf = sign_in(client)
    project = client.post(
        "/api/v1/projects",
        json={"name": "流式契约"},
        headers=headers(csrf),
    ).json()["id"]
    episode = client.post(
        f"/api/v1/projects/{project}/episodes", json={"episode_no": 2}, headers=headers(csrf)
    ).json()["id"]
    with factory() as db:
        run = t.AnalysisRun(
            owner_id="user-a",
            episode_id=episode,
            kind="analyze",
            state="failed",
            error_json={"code": "TEST_ONLY", "message": "合成中断"},
        )
        db.add(run)
        db.flush()
        db.add(
            t.GenerationPreview(
                run_id=run.id,
                revision=2,
                payload={"phase": "writing", "segments": [{"text": "合成已收到文字"}]},
            )
        )
        db.commit()
        run_id = run.id
    return client, factory, csrf, project, episode, run_id


def test_preview_and_sse_are_owner_scoped_and_keep_failed_text(api):
    client, _, _, project, _, run_id = setup(api)
    response = client.get(f"/api/v1/jobs/{run_id}/preview")
    assert response.status_code == 200
    assert (
        response.json()["terminal"] and response.json()["preview"]["segments"][0]["text"] == "合成已收到文字"
    )
    stream = client.get(f"/api/v1/jobs/{run_id}/events")
    assert stream.status_code == 200 and stream.headers["content-type"].startswith("text/event-stream")
    assert "event: preview" in stream.text and '"revision": 2' in stream.text
    assert stream.headers["x-accel-buffering"] == "no"
    sign_in(client, "b")
    assert client.get(f"/api/v1/jobs/{run_id}/preview").status_code == 404
    assert client.get(f"/api/v1/jobs/{run_id}/events").status_code == 404
    assert client.get(f"/api/v1/projects/{project}").status_code == 404


def test_prior_context_is_version_pinned_excludes_future_and_other_projects(api):
    _, factory, _, project, episode_id, _ = setup(api)
    with factory() as db:
        run = db.scalar(select(t.AnalysisRun).where(t.AnalysisRun.episode_id == episode_id))
        for number, name in [(1, "前文人物"), (3, "未来不能出现")]:
            episode = t.Episode(project_id=project, episode_no=number)
            db.add(episode)
            db.flush()
            version = t.ScriptVersion(
                episode_id=episode.id,
                created_by="system",
                label="synthetic context",
                source_run_id=run.id,
                snapshot={"characters": [{"id": f"c{number}", "name": name}], "scenes": [], "segments": []},
            )
            db.add(version)
            db.flush()
            episode.current_version_id = version.id
        db.commit()
        episode = db.get(t.Episode, episode_id)
        context = project_context(db, episode, "user-a")
        assert [c["name"] for c in context["characters"]] == ["前文人物"]
        assert context["cast_sources"][0]["legacy_source_id"]
        with pytest.raises(AppError, match="NOT_FOUND"):
            project_context(db, episode, "user-b")


def test_preview_cannot_be_written_after_lease_loss_or_become_published(api):
    _, factory, _, _, episode_id, run_id = setup(api)
    with factory() as db:
        db.get(t.AnalysisRun, run_id).state = "queued"
        db.commit()
    lease = Lease(run_id, factory)
    assert lease.acquire()
    writer = PreviewWriter(lease, {})
    writer.delta(
        '{"characters":[],"scenes":[],"segments":[{"id":"a","type":"dialogue","text":"只收到一半', 0, 0
    )
    with factory() as db:
        preview = db.get(t.GenerationPreview, run_id)
        assert preview.payload["segments"][0]["text"] == "只收到一半"
        assert db.get(t.Episode, episode_id).current_version_id is None
        assert not db.scalar(select(t.ScriptVersion).where(t.ScriptVersion.episode_id == episode_id))
        db.get(t.AnalysisRun, run_id).lease_owner = "other-worker"
        db.commit()
    with pytest.raises(AppError, match="LEASE_LOST"):
        writer.state("published")


def test_project_cast_keeps_early_characters_when_recent_plot_window_moves_on(api):
    _, factory, _, project, episode_id, run_id = setup(api)
    with factory() as db:
        target = db.get(t.Episode, episode_id)
        target.episode_no = 6
        db.flush()
        for n in [1, 3, 4, 5]:
            previous = t.Episode(project_id=project, episode_no=n)
            db.add(previous)
            db.flush()
            version = t.ScriptVersion(
                episode_id=previous.id,
                created_by="system",
                source_run_id=run_id,
                label="synthetic",
                snapshot={
                    "characters": [{"id": "early", "name": "第一集人物"}] if n == 1 else [],
                    "scenes": [],
                    "segments": [],
                },
            )
            db.add(version)
            db.flush()
            previous.current_version_id = version.id
        db.commit()
        context = project_context(db, target, "user-a")
        assert [e["episode_no"] for e in context["earlier_episodes"]] == [3, 4, 5]
        assert [c["name"] for c in context["characters"]] == ["第一集人物"]
        assert context["cast_sources"][0]["episode_no"] == 1
