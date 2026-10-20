from sqlalchemy import select

from conftest import headers, sign_in
from test_editing import seed
from app.models import tables as t


def test_same_person_os_split_cannot_merge_with_spoken_and_survives_undo(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    root = f"/api/v1/episodes/{episode}"
    original = client.get(root + "/current-script").json()
    body = {
        "expected_revision": script.revision,
        "split_at": 3,
        "boundary_ms": 2000,
        "second_character_id": script.characters[0].id,
        "first_delivery": "inner_monologue",
        "second_delivery": "spoken",
    }
    result = client.post(root + f"/segments/{script.segments[0].id}/split", json=body, headers=headers(csrf))
    assert result.status_code == 200, result.text
    split = result.json()
    assert [s["delivery"] for s in split["segments"]] == ["inner_monologue", "spoken"]
    merge_body = {"expected_revision": split["revision"], "segment_ids": [s["id"] for s in split["segments"]]}
    assert client.post(root + "/segment-merges", json=merge_body, headers=headers(csrf)).status_code == 422
    assert "测试人物os：你竟然" in client.get(root + "/screenplay").json()["text"]
    assert (
        client.patch(
            root + f"/segments/{split['segments'][0]['id']}",
            json={"expected_revision": 1, "delivery": "spoken"},
            headers=headers(csrf),
        ).status_code
        == 409
    )
    restored = client.patch(
        root + "/current-script",
        json={
            "expected_revision": split["revision"],
            "scenes": original["scenes"],
            "segments": original["segments"],
            "review_issues": original["review_issues"],
        },
        headers=headers(csrf),
    )
    assert restored.status_code == 200, restored.text
    assert len(restored.json()["segments"]) == 1 and restored.json()["segments"][0]["delivery"] == "spoken"
    with factory() as db:
        assert not db.scalar(select(t.ScriptVersion))


def test_action_creation_is_scoped_idempotent_and_keeps_overlap(api):
    client, factory = api
    episode, script = seed(factory)
    csrf = sign_in(client)
    root = f"/api/v1/episodes/{episode}"
    body = {
        "expected_revision": script.revision,
        "scene_id": script.scenes[0].id,
        "start_ms": 1500,
        "end_ms": 2500,
        "text": "测试人物放下茶杯。",
    }
    for extra in ({"scene_id": "foreign"}, {"end_ms": 9999}, {"character_id": "foreign"}, {"text": "   "}):
        assert (
            client.post(root + "/actions", json={**body, **extra}, headers=headers(csrf)).status_code == 422
        )
    request_headers = headers(csrf, "add-observed-action")
    response = client.post(root + "/actions", json=body, headers=request_headers)
    assert response.status_code == 200, response.text
    assert client.post(root + "/actions", json=body, headers=request_headers).json() == response.json()
    action = next(s for s in response.json()["segments"] if s["type"] == "action")
    assert action["original_text"] == "" and action["timing_quality"] == "manual"
    assert action["start_ms"] == 1500 and action["end_ms"] == 2500
    assert "△测试人物放下茶杯。" in client.get(root + "/screenplay").json()["text"]
    assert (
        client.patch(
            root + f"/segments/{action['id']}",
            json={"expected_revision": response.json()["revision"], "delivery": "inner_monologue"},
            headers=headers(csrf),
        ).status_code
        == 422
    )
    csrf_b = sign_in(client, "b")
    assert client.post(root + "/actions", json=body, headers=headers(csrf_b)).status_code == 404
    with factory() as db:
        assert not db.scalar(select(t.ModelUsage))
