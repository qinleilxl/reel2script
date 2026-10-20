"""Contract regressions only; these synthetic observations are never recognition evidence."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from docx import Document
from pydantic import ValidationError

from app.exporters.documents import export_script, preview_book
from app.exporters.screenplay import clean_action, format_screenplay
from app.pipelines.normalize import merge_drafts
from app.pipelines.preview import PreviewWriter
from app.pipelines.subtitles import map_subtitles
from app.schemas.script import Draft, Evidence, Segment


def source():
    draft = Draft.model_validate_json(Path("tests/fixtures/omni.synthetic.json").read_text())
    first = draft.segments[0]
    first.text, first.delivery = "不能再等了。", "inner_monologue"
    first.start_ms, first.end_ms = 1000, 2000
    first.delivery_evidence = ["audio_treatment", "scene_context"]
    draft.segments.extend(
        [
            first.model_copy(
                update={
                    "id": "spoken",
                    "text": "你先出去。",
                    "delivery": "spoken",
                    "start_ms": 2000,
                    "end_ms": 3000,
                }
            ),
            first.model_copy(
                update={
                    "id": "action",
                    "type": "action",
                    "text": "测试人物放下茶杯。",
                    "delivery": "spoken",
                    "start_ms": 1500,
                    "end_ms": 2500,
                }
            ),
        ]
    )
    return draft


def test_same_role_os_and_speech_stay_separate_across_mapping_and_preview():
    draft = source()
    shared = Evidence(
        kind="subtitle",
        start_ms=1000,
        end_ms=3000,
        text="不能再等了。你先出去。",
        metadata={"subtitle_kind": "dialogue_subtitle", "source": "subtitle_track", "reliable": True},
    )
    original = draft.model_dump()
    script = map_subtitles(draft, [shared], 6000, "ep", "asset", "run")
    by_id = {s.id: s for s in script.segments}
    assert by_id["spoken"].delivery == "spoken"
    assert by_id[draft.segments[0].id].delivery == "inner_monologue"
    assert [(s.start_ms, s.end_ms) for s in script.segments if s.type == "dialogue"] == [
        (1000, 2000),
        (2000, 3000),
    ]
    assert by_id["action"].text == "测试人物放下茶杯。"
    assert by_id["action"].start_ms < by_id[draft.segments[0].id].end_ms
    observation = next(e for e in script.evidence if e.kind == "omni" and e.text == "不能再等了。")
    assert observation.metadata["delivery_evidence"] == ["audio_treatment", "scene_context"]
    assert observation.metadata["calibrated"] is False
    writer = PreviewWriter(None, {})
    writer.save = lambda **_: None
    writer.delta(draft.model_dump_json(), 0, 0)
    assert writer.payload["segments"][0]["delivery"] == "inner_monologue"
    writer.draft(draft)
    writer.mapped(script, 6000, 6000, final=True)
    assert writer.payload["segments"][0]["delivery"] == "inner_monologue"
    assert draft.model_dump() == original


def test_delivery_boundaries_are_not_deduplicated_as_the_same_event():
    draft = source()
    other = draft.model_copy(deep=True)
    other.segments = [draft.segments[0].model_copy(update={"delivery": "spoken"})]
    result = merge_drafts([(draft, 0), (other, 0)], 6000)
    assert len([s for s in result.segments if s.text == "不能再等了。"]) == 2


def test_uncertain_delivery_keeps_role_and_text_but_requires_review():
    draft = source()
    draft.segments[0].delivery = "unknown"
    result = map_subtitles(draft, [], 6000, "ep", "asset", "run")
    segment = next(s for s in result.segments if s.id == draft.segments[0].id)
    assert segment.character_id == draft.segments[0].character_id
    assert segment.verification.requires_human_review
    assert segment.verification.status == "unverified" and not result.review_issues
    assert "测试人物（发声方式待确认）：不能再等了。" in format_screenplay(result).text


@pytest.mark.parametrize("marker,expected", [("os", "inner_monologue"), ("vo", "voice_over")])
def test_old_explicit_labels_migrate_but_structured_corrections_win(marker, expected):
    script = map_subtitles(source(), [], 6000, "ep", "asset", "run")
    raw = script.segments[0].model_dump(exclude={"delivery"})
    raw["text"] = f"测试人物{marker}：原文。"
    legacy = Segment.model_validate(raw)
    assert legacy.delivery == expected
    script.segments = [legacy]
    assert f"测试人物{marker}：原文。" in format_screenplay(script).text
    legacy.delivery = "spoken"
    assert "测试人物：原文。" in format_screenplay(script).text
    raw["text"] = "不能再等了。"
    assert Segment.model_validate(raw).delivery == "spoken"  # No semantic guessing on old drafts.


def test_non_dialogue_cannot_be_tagged_as_an_inner_monologue():
    raw = source().model_dump()
    raw["segments"][-1]["delivery"] = "inner_monologue"
    with pytest.raises(ValidationError, match="发声方式仅用于对白"):
        Draft.model_validate(raw)


def test_all_export_formats_preserve_os_vo_actions_and_original_text(tmp_path):
    draft = source()
    draft.segments[1].delivery = "voice_over"
    script = map_subtitles(draft, [], 6000, "ep", "asset", "run")
    before = script.model_dump()
    for kind in ("txt", "json", "srt", "docx"):
        path = tmp_path / f"script.{kind}"
        export_script(script, path, kind)
        if kind == "json":
            payload = json.loads(path.read_text())
            assert {s["delivery"] for s in payload["segments"]} == {"inner_monologue", "spoken", "voice_over"}
            assert any(s["type"] == "action" for s in payload["segments"])
        elif kind == "srt":
            with ZipFile(path) as archive:
                text = archive.read("第001集.srt").decode()
            assert "（内心OS）不能再等了。" in text and "（画外音VO）你先出去。" in text
            assert "放下茶杯" not in text  # Actions remain screenplay lines, not fabricated subtitles.
            assert text in preview_book([(1, script)], kind)
        else:
            text = (
                "\n".join(p.text for p in Document(path).paragraphs) if kind == "docx" else path.read_text()
            )
            assert "测试人物os：不能再等了。" in text
            assert "测试人物vo：你先出去。" in text
            assert "△测试人物放下茶杯。" in text
    assert script.model_dump() == before


def test_action_filter_keeps_visible_behaviour_with_visual_intro():
    assert clean_action("画面中出现测试人物抬眼，另一人拱手，镜头拉近。") == "测试人物抬眼，另一人拱手。"
    assert clean_action("测试人物放下茶杯。\n画面叠加红色特效。") == "测试人物放下茶杯。"
    assert clean_action("画面中的墙上时钟指向一点十五分。") == "墙上时钟指向一点十五分。"
