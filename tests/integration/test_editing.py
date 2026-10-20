import json
from pathlib import Path
from sqlalchemy import select
from conftest import sign_in, headers
from app.models import tables as t
from app.schemas.script import Draft, Evidence, Character
from app.verification.engine import verify
from app.pipelines.persistence import publish


def seed(factory):
    with factory() as db:
        project = t.Project(owner_id="user-a", name="纯合成复核测试", authorized_use_scope="test")
        db.add(project)
        db.flush()
        episode = t.Episode(project_id=project.id, episode_no=1, duration_ms=6000, state="ready")
        db.add(episode)
        db.flush()
        run = t.AnalysisRun(episode_id=episode.id, owner_id="user-a", state="ready_with_issues")
        db.add(run)
        db.flush()
        draft = Draft.model_validate_json(Path("tests/fixtures/omni.synthetic.json").read_text())
        # These values exist only in an isolated test DB. No production fixture fallback.
        script = verify(
            draft,
            [Evidence(kind="asr", start_ms=1000, end_ms=3000, text="你居然来了。", model="synthetic")],
            [],
            [],
            6000,
            episode.id,
            "synthetic-asset",
            run.id,
            sampling_rate=0,
        )
        script.characters.append(Character(id="synthetic-speaker-two", name="测试说话人二"))
        publish(db, episode, script)
        db.commit()
        return episode.id, script


def test_current_edit_conflict_and_no_version_history(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    path = f"/api/v1/episodes/{episode}/segments/{script.segments[0].id}"
    body = {
        "expected_revision": script.revision,
        "text": "当前稿直接修改",
        "start_ms": 1100,
        "end_ms": 3100,
        "confirm": True,
    }
    response = client.patch(path, json=body, headers=headers(csrf))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["id"] == script.version_id and result["revision"] == script.revision + 1
    assert "version_id" not in result and "human_locked" not in result["segments"][0]
    assert result["segments"][0]["original_text"] == script.segments[0].original_text
    assert result["segments"][0]["verification"]["status"] == "human_verified"
    assert client.patch(path, json=body, headers=headers(csrf)).status_code == 409
    with factory() as db:
        assert not db.scalar(select(t.ScriptVersion))
        assert not db.scalar(select(t.SegmentRevision))
        assert len(db.scalars(select(t.CurrentScript)).all()) == 1
        assert db.get(t.CurrentScript, result["id"]).snapshot["segments"][0]["text"] == "当前稿直接修改"
    assert client.get(f"/api/v1/episodes/{episode}/versions").status_code == 404


def test_resolve_actual_issue_and_owner_scope(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    path = f"/api/v1/episodes/{episode}/review-issues/{script.review_issues[0].id}/resolve"
    response = client.post(
        path, json={"expected_revision": script.revision, "action": "adopt_asr"}, headers=headers(csrf)
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["segments"][0]["text"] == "你居然来了。"
    assert result["review_issues"][0]["status"] == "resolved"
    sign_in(client, "b")
    for suffix in [
        "/current-script",
        "/screenplay",
        "/playback",
        "/jobs",
        "/review-issues",
        f"/evidence/{script.evidence[0].id}",
    ]:
        assert client.get(f"/api/v1/episodes/{episode}{suffix}").status_code == 404


def test_text_only_edit_does_not_claim_manual_timing(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    segment = script.segments[0]
    response = client.patch(
        f"/api/v1/episodes/{episode}/segments/{segment.id}",
        json={
            "expected_revision": script.revision,
            "text": "只修改文字",
            "start_ms": segment.start_ms,
            "end_ms": segment.end_ms,
        },
        headers=headers(csrf),
    )
    assert response.status_code == 200, response.text
    assert response.json()["segments"][0]["timing_quality"] == segment.timing_quality


def test_direct_regeneration_replaces_manual_current_and_range(api):
    from app.pipelines.persistence import current_script, replace_range

    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    manual = client.patch(
        f"/api/v1/episodes/{episode}/segments/{script.segments[0].id}",
        json={"expected_revision": script.revision, "text": "人工修改也可重生成"},
        headers=headers(csrf),
    ).json()
    with factory() as db:
        row = db.get(t.Episode, episode)
        source = current_script(db, row)
        source.segments[0].human_locked = True  # Legacy marker must have no protection effect.
        replacement = script.model_copy(deep=True)
        replacement.segments[0].text = "明确重生成结果"
        source = replace_range(source, replacement, 1000, 3000)
        publish(db, row, source)
        db.commit()
    result = client.get(f"/api/v1/episodes/{episode}/current-script").json()
    assert result["id"] == manual["id"]
    assert result["segments"][0]["text"] == "明确重生成结果"
    with factory() as db:
        assert not db.scalar(select(t.ScriptVersion))


def test_screenplay_follows_current_and_is_owner_scoped(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    path = f"/api/v1/episodes/{episode}/screenplay"
    before = client.get(path).json()
    assert before["current_script_id"] == script.version_id and "version_id" not in before
    assert "测试人物：你竟然来了。" in before["text"]
    response = client.patch(
        f"/api/v1/episodes/{episode}/segments/{script.segments[0].id}",
        json={"expected_revision": script.revision, "text": "修改后的文字"},
        headers=headers(csrf),
    )
    assert response.status_code == 200, response.text
    assert "修改后的文字" in client.get(path).json()["text"]
    sign_in(client, "b")
    assert client.get(path).status_code == 404


def test_split_current_preserves_provenance_and_conflicts(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    segment = script.segments[0]
    path = f"/api/v1/episodes/{episode}/segments/{segment.id}/split"
    body = {
        "expected_revision": script.revision,
        "split_at": 3,
        "boundary_ms": 2000,
        "second_character_id": "synthetic-speaker-two",
    }
    response = client.post(path, json=body, headers=headers(csrf))
    assert response.status_code == 200, response.text
    first, second = response.json()["segments"]
    assert first["text"] == "你竟然" and second["text"] == "来了。"
    assert second["character_id"] == "synthetic-speaker-two"
    assert first["end_ms"] == second["start_ms"] == 2000
    assert set(segment.evidence_ids) <= set(second["evidence_ids"])
    assert all("human_locked" not in s for s in [first, second])
    assert client.post(path, json=body, headers=headers(csrf)).status_code == 409
    with factory() as db:
        current = db.get(t.CurrentScript, response.json()["id"])
        assert len(current.snapshot["segments"]) == 2
        assert not db.scalar(select(t.ScriptVersion))


def test_split_rejects_invalid_boundary_and_foreign_role(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    segment = script.segments[0]
    path = f"/api/v1/episodes/{episode}/segments/{segment.id}/split"
    body = {"expected_revision": script.revision, "split_at": 3, "boundary_ms": 2000}
    for extra in [{"split_at": 100}, {"boundary_ms": segment.end_ms}, {"second_character_id": "unknown"}]:
        assert client.post(path, json={**body, **extra}, headers=headers(csrf)).status_code == 422
    assert client.get(f"/api/v1/episodes/{episode}/current-script").json()["revision"] == script.revision


def test_cannot_adopt_asr_across_speakers(api):
    client, factory = api
    episode, script = seed(factory)
    with factory() as db:
        record = db.get(t.CurrentScript, script.version_id)
        snapshot = dict(record.snapshot)
        snapshot["segments"] = [
            *snapshot["segments"],
            {
                **snapshot["segments"][0],
                "id": "other-turn",
                "character_id": "synthetic-speaker-two",
                "text": "另一个人的回应",
                "start_ms": 2000,
                "end_ms": 3000,
            },
        ]
        record.snapshot = snapshot
        db.commit()
    csrf = sign_in(client)
    response = client.post(
        f"/api/v1/episodes/{episode}/review-issues/{script.review_issues[0].id}/resolve",
        json={"expected_revision": script.revision, "action": "adopt_asr"},
        headers=headers(csrf),
    )
    assert response.status_code == 422 and response.json()["error"]["code"] == "ASR_MULTI_TURN"


def test_merge_delete_and_session_restore_keep_evidence(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    root = f"/api/v1/episodes/{episode}"
    original = client.get(root + "/current-script").json()
    response = client.post(
        root + f"/segments/{script.segments[0].id}/split",
        json={
            "expected_revision": original["revision"],
            "split_at": 3,
            "boundary_ms": 2000,
            "second_character_id": script.segments[0].character_id,
        },
        headers=headers(csrf),
    )
    split = response.json()
    merged = client.post(
        root + "/segment-merges",
        json={"expected_revision": split["revision"], "segment_ids": [s["id"] for s in split["segments"]]},
        headers=headers(csrf),
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["segments"][0]["text"].replace("\n", "") == script.segments[0].text
    removed = client.request(
        "DELETE",
        root + f"/segments/{script.segments[0].id}",
        json={"expected_revision": merged.json()["revision"]},
        headers=headers(csrf),
    )
    assert removed.status_code == 200, removed.text
    assert not removed.json()["segments"] and removed.json()["evidence"]
    restored = client.patch(
        root + "/current-script",
        json={
            "expected_revision": removed.json()["revision"],
            "segments": original["segments"],
            "scenes": original["scenes"],
            "review_issues": original["review_issues"],
        },
        headers=headers(csrf),
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["segments"][0]["text"] == original["segments"][0]["text"]


def test_active_generation_blocks_edit_and_completion_resets_on_edit(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    root = f"/api/v1/episodes/{episode}"
    assert (
        client.post(
            root + "/review-completion", json={"expected_revision": script.revision}, headers=headers(csrf)
        ).status_code
        == 200
    )
    with factory() as db:
        run = t.AnalysisRun(owner_id="user-a", episode_id=episode, kind="range", state="queued")
        db.add(run)
        db.commit()
        run_id = run.id
    body = {"expected_revision": script.revision, "text": "不会在生成期间提交"}
    assert (
        client.patch(
            root + f"/segments/{script.segments[0].id}", json=body, headers=headers(csrf)
        ).status_code
        == 409
    )
    with factory() as db:
        db.get(t.AnalysisRun, run_id).state = "failed"
        db.commit()
    assert (
        client.patch(
            root + f"/segments/{script.segments[0].id}", json=body, headers=headers(csrf)
        ).status_code
        == 200
    )
    with factory() as db:
        assert db.get(t.Episode, episode).review_completed_at is None


def test_frozen_current_export_and_four_offline_formats(api, tmp_path):
    from app.exporters.documents import export_script
    from docx import Document
    from zipfile import ZipFile

    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    response = client.post(
        f"/api/v1/episodes/{episode}/exports", json={"format": "docx"}, headers=headers(csrf)
    )
    assert response.status_code == 200, response.text
    client.patch(
        f"/api/v1/episodes/{episode}/segments/{script.segments[0].id}",
        json={"expected_revision": script.revision, "text": "导出提交后的新文字"},
        headers=headers(csrf),
    )
    with factory() as db:
        record = db.get(t.Export, response.json()["export_id"])
        assert record.input_json["episodes"][0]["script"]["segments"][0]["text"] == script.segments[0].text
        assert record.script_version_id is None
    for format in ["json", "docx", "txt", "srt"]:
        path = tmp_path / f"export.{format}"
        export_script(script, path, format)
        if format == "json":
            data = json.loads(path.read_text())
            assert data["id"] == script.version_id and data["evidence"]
        elif format == "docx":
            text = "\n".join(p.text for p in Document(path).paragraphs)
            assert "未解决问题" not in text and "你竟然来了。" in text
        elif format == "txt":
            assert "你竟然来了。" in path.read_text()
        else:
            with ZipFile(path) as archive:
                content = archive.read("第001集.srt").decode()
                assert "00:00:01,000 --> 00:00:03,000" in content and "你竟然来了。" in content


def test_subtitle_pipeline_never_calls_asr_vad_or_verifier(api, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from app.pipelines import analysis
    import app.providers.ocr as ocr
    import app.providers.qwen as qwen
    import app.providers.vad as vad
    import app.providers.secondary as secondary
    import app.verification.engine as verifier

    _, factory = api
    from app.config import settings

    config = settings().model_copy(update={"work_dir": str(tmp_path)})
    monkeypatch.setattr(analysis, "settings", lambda: config)
    episode_id, old = seed(factory)
    with factory() as db:
        asset = t.MediaAsset(
            owner_id="user-a",
            episode_id=episode_id,
            kind="source",
            r2_key="synthetic-subtitle-test",
            mime_type="video/mp4",
            size_bytes=1,
            status="ready",
        )
        db.add(asset)
        db.flush()
        db.get(t.Episode, episode_id).source_media_asset_id = asset.id
        run = t.AnalysisRun(
            episode_id=episode_id,
            owner_id="user-a",
            kind="analyze",
            config_json={"mode": "subtitle_timeline", "base_version_id": old.version_id},
        )
        db.add(run)
        db.commit()
        run_id = run.id
    source = Draft.model_validate_json(Path("tests/fixtures/omni.synthetic.json").read_text())

    def forbidden(*args, **kwargs):
        raise AssertionError("ASR/VAD/automatic verification must stay disabled")

    monkeypatch.setattr(qwen, "QwenASR", forbidden)
    monkeypatch.setattr(vad, "detect_speech", forbidden)
    monkeypatch.setattr(verifier, "verify", forbidden)
    monkeypatch.setattr(secondary, "review_visual", forbidden)
    monkeypatch.setattr(
        analysis, "QwenOmni", lambda _: SimpleNamespace(prompt_version="synthetic-subtitle-test")
    )
    monkeypatch.setattr(analysis, "prepare_media", lambda _: {"has_audio": True, "playback_key": "synthetic"})
    monkeypatch.setattr(
        analysis, "Storage", lambda _: SimpleNamespace(sign_get=lambda _: "synthetic.invalid")
    )
    monkeypatch.setattr(analysis, "provider_call", lambda *args: {"data": source.model_dump()})
    seen = []

    def test_stage(lease, key, inputs, function):
        seen.append(key)
        return function(None, lambda **_: None)

    monkeypatch.setattr(analysis, "stage", test_stage)
    monkeypatch.setattr(
        ocr,
        "subtitle_evidence",
        lambda *args, **kwargs: {
            "data": [
                Evidence(
                    kind="subtitle",
                    text="你竟然来了",
                    start_ms=1000,
                    end_ms=3000,
                    metadata={"subtitle_kind": "dialogue_subtitle"},
                ).model_dump()
            ]
        },
    )
    from app.workers.runtime import Lease

    lease = Lease(run_id, factory)
    assert lease.acquire()
    assert analysis.analyze(lease) == "ready"
    assert set(seen[:2]) == {"analyzing_omni:0", "detecting_subtitles"}
    assert seen[2:] == ["mapping_subtitles"]
    with factory() as db:
        result = db.get(t.AnalysisRun, run_id)
        snapshot = db.get(t.CurrentScript, result.config_json["result_current_script_id"]).snapshot
        assert snapshot["workflow_mode"] == "subtitle_timeline"
        assert not snapshot["review_issues"]
        assert not db.scalar(select(t.VerificationRun).where(t.VerificationRun.run_id == run_id))
        assert not db.scalar(select(t.ASRUtterance).where(t.ASRUtterance.run_id == run_id))
