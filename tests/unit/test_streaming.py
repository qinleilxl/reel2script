"""Synthetic protocol fixtures only; never used as production recognition output."""

import json
from pathlib import Path
import httpx
import pytest
from app.config import Settings
from app.errors import AppError
from app.providers.qwen import QwenOmni
from app.providers.partial_json import partial_draft
from app.pipelines.context import contextualize
from app.pipelines.subtitles import map_subtitles
from app.schemas.script import Draft, Evidence


def fixture():
    return json.loads(Path("tests/fixtures/omni.synthetic.json").read_text())


def provider(lines, inspect=None):
    def respond(request):
        if inspect:
            inspect(json.loads(request.content))
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content="\n\n".join(lines) + "\n\n"
        )

    return QwenOmni(
        Settings(_env_file=None, dashscope_api_key="synthetic", dashscope_base_url="https://test.invalid"),
        httpx.Client(transport=httpx.MockTransport(respond)),
    )


def event(text="", finish=None, usage=None):
    return "data: " + json.dumps(
        {
            "id": "synthetic-stream",
            "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": finish}]
            if usage is None
            else [],
            "usage": usage,
        },
        ensure_ascii=False,
    )


def test_stream_uses_true_provider_deltas_preserves_usage_and_context():
    value = fixture()
    segment = value["segments"][0]
    value["segments"][0] = {
        k: segment[k]
        for k in [
            "id",
            "scene_id",
            "type",
            "character_id",
            "text",
            "start_ms",
            "end_ms",
            "timing_quality",
            "uncertainty_notes",
        ]
    }
    content = json.dumps(value, ensure_ascii=False)
    end_text = content.index("你竟然") + 3
    slices = [content[:end_text], content[end_text : end_text + 4], content[end_text + 4 :]]
    received = []

    def inspect(body):
        assert body["stream"] is True and body["stream_options"]["include_usage"]
        assert body["reasoning_effort"] == "low"
        assert "前集人物" in body["messages"][0]["content"][1]["text"]

    result = provider(
        [
            *(event(t) for t in slices),
            event(finish="stop"),
            event(usage={"prompt_tokens": 10, "completion_tokens": 20}),
            "data: [DONE]",
        ],
        inspect,
    ).generate(
        "https://test.invalid/media",
        context={"characters": [{"name": "前集人物"}]},
        on_delta=lambda text: received.append(partial_draft(text)),
    )
    assert result.data.segments[0].text == "你竟然来了。"
    assert received[0]["segments"][0]["text"] == "你竟然"
    assert "start_ms" not in received[0]["segments"][0]
    assert result.usage == {"prompt_tokens": 10, "completion_tokens": 20}
    assert len(result.raw["stream_chunks"]) == 5


@pytest.mark.parametrize("ending", [[], [event(finish="length"), "data: [DONE]"], [event(finish="stop")]])
def test_incomplete_stream_keeps_partial_evidence_without_success(ending):
    content = json.dumps(fixture(), ensure_ascii=False)
    with pytest.raises(AppError) as error:
        provider([event(content), *ending]).generate("https://test.invalid/media", on_delta=lambda _: None)
    assert error.value.code == "MODEL_STREAM_INCOMPLETE"
    assert error.value.raw_response["choices"][0]["message"]["content"] == content


def test_stream_error_event_does_not_publish_even_a_valid_json_prefix():
    with pytest.raises(AppError) as error:
        provider([event(json.dumps(fixture())), 'data: {"error":{"code":"quota"}}']).generate(
            "https://test.invalid/media", on_delta=lambda _: None
        )
    assert error.value.code == "MODEL_STREAM_FAILED" and error.value.raw_response["stream_chunks"]


def test_partial_json_handles_escapes_without_raw_json_or_broken_unicode():
    value = {
        "characters": [],
        "scenes": [],
        "segments": [{"id": "x", "type": "dialogue", "text": '他说："你好"\n第二行\\结尾😀'}],
    }
    text = json.dumps(value, ensure_ascii=True)
    for n in range(1, len(text) + 1):
        preview = partial_draft(text[:n])
        for segment in preview["segments"]:
            segment.get("text", "").encode("utf-8")
    assert partial_draft(text) == value


def test_known_alias_resolves_to_same_identity_but_self_address_does_not():
    source = Draft.model_validate(fixture())
    context = {"characters": [{"id": "prior-id", "name": "陈老师", "aliases": ["使君"]}]}
    source.characters[0].name = "使君"
    original = source.model_dump()
    result = contextualize(source, context)
    assert result.characters[0].name == "陈老师" and result.characters[0].id == "prior-id"
    assert result.segments[0].character_id == "prior-id" and source.model_dump() == original
    source.characters[0].name = "下官"
    result = contextualize(source, context)
    assert result.characters[0].name == "未知人物（待确认）"
    assert result.characters[0].id != "prior-id"


def test_subtitle_cards_anchor_one_natural_turn_and_do_not_overwrite_it():
    source = Draft.model_validate(fixture())
    source.segments[0].text = "使君，活动安排，学校可有定议？"
    source.segments[0].end_ms = 4500
    cues = [
        Evidence(
            kind="subtitle",
            text=text,
            start_ms=a,
            end_ms=b,
            metadata={"source": "burned_in_ocr", "subtitle_kind": "dialogue_subtitle"},
        )
        for text, a, b in [
            ("使君", 500, 1500),
            ("活动安排", 1500, 2500),
            ("学校可有定议", 3000, 4000),
            ("小", 4500, 5000),
        ]
    ]
    result = map_subtitles(source, cues, 6000, "ep", "asset", "run")
    assert len(result.segments) == 1
    assert result.segments[0].text == source.segments[0].text
    assert (result.segments[0].start_ms, result.segments[0].end_ms) == (500, 4000)
    assert {c.id for c in cues[:3]} <= set(result.segments[0].evidence_ids)
    assert {c.id for c in cues} <= {e.id for e in result.evidence}
    assert not result.review_issues


def test_adjacent_same_speaker_turns_are_preserved_even_without_an_action():
    source = Draft.model_validate(fixture())
    first = source.segments[0]
    first.text = "第一句。"
    first.end_ms = 2000
    second = first.model_copy(update={"id": "second", "text": "第二句。", "start_ms": 2000, "end_ms": 3000})
    source.segments.append(second)
    result = map_subtitles(source, [], 6000, "ep", "asset", "run")
    assert [s.text for s in result.segments] == ["第一句。", "第二句。"]
    source.segments.insert(
        1,
        first.model_copy(
            update={
                "id": "action",
                "type": "action",
                "text": "测试人物转身。",
                "start_ms": 2000,
                "end_ms": 2100,
            }
        ),
    )
    assert len(map_subtitles(source, [], 6000, "ep", "asset", "run").segments) == 3


def test_unknown_speakers_are_never_merged_by_a_shared_placeholder_name():
    from app.pipelines.normalize import merge_drafts

    source = Draft.model_validate(fixture())
    source.characters[0].name = "未知人物（待确认）"
    source.characters.append(source.characters[0].model_copy(update={"id": "unknown-2"}))
    source.segments[0].end_ms = 2000
    source.segments.append(
        source.segments[0].model_copy(
            update={"id": "line-2", "character_id": "unknown-2", "start_ms": 2000, "end_ms": 3000}
        )
    )
    merged = merge_drafts([(source, 0)], 6000)
    assert len(merged.characters) == 2
    result = map_subtitles(merged, [], 6000, "ep", "asset", "run")
    assert len(result.segments) == 2 and result.segments[0].character_id != result.segments[1].character_id
