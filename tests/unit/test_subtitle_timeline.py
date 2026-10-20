"""Synthetic fixtures only: source authority, no automatic verdicts, immutable inputs."""

from pathlib import Path
import pytest
from app.schemas.api import AnalyzeInput
from app.schemas.script import Draft, Evidence
from app.pipelines.subtitles import map_subtitles
from app.exporters.screenplay import format_screenplay
from app.errors import AppError


def draft():
    return Draft.model_validate_json(Path("tests/fixtures/omni.synthetic.json").read_text())


def test_subtitle_default_rejects_automatic_review_mode():
    assert AnalyzeInput().mode == "subtitle_timeline"
    with pytest.raises(ValueError):
        AnalyzeInput(mode="professional_auto_verify")


def test_actual_subtitle_text_and_time_take_priority_without_review():
    source = draft()
    source.segments[0].text = "你居然来了。"
    original = source.model_dump()
    caption = Evidence(
        kind="subtitle",
        start_ms=1200,
        end_ms=2800,
        text="你竟然来了",
        metadata={"subtitle_kind": "dialogue_subtitle", "reliable": True, "source": "subtitle_track"},
    )
    script = map_subtitles(source, [caption], 6000, "ep", "asset", "run")
    dialogue = next(s for s in script.segments if s.type == "dialogue")
    assert dialogue.text == "你竟然来了" and dialogue.original_text == "你居然来了。"
    assert (dialogue.start_ms, dialogue.end_ms) == (1200, 2800)
    assert caption.id in dialogue.evidence_ids
    assert dialogue.verification.status == "unverified"
    assert not script.review_issues and script.verification_summary["enabled"] is False
    assert script.workflow_mode == "subtitle_timeline" and source.model_dump() == original


def test_overlay_and_effects_are_excluded_while_actor_action_and_dialogue_survive():
    source = draft()
    source.segments.extend(
        [
            source.segments[0].model_copy(
                update={"id": "overlay", "type": "onscreen_text", "text": "州衙正厅"}
            ),
            source.segments[0].model_copy(
                update={"id": "action", "type": "action", "text": "测试人物皱眉，画面出现视觉扭曲特效。"}
            ),
        ]
    )
    original = source.model_dump()
    script = map_subtitles(source, [], 6000, "ep", "asset", "run")
    result = format_screenplay(script)
    assert "△测试人物皱眉。" in result.text
    assert "特效" not in result.text and "州衙正厅" not in result.text
    assert "你竟然来了。" in result.text
    assert any(e.text == "州衙正厅" for e in script.evidence)
    assert source.model_dump() == original


def test_subtitle_overlay_cannot_create_dialogue_and_large_timing_overrun_fails():
    source = draft()
    cue = Evidence(
        kind="subtitle", start_ms=1000, end_ms=2000, text="第1集", metadata={"subtitle_kind": "overlay"}
    )
    script = map_subtitles(source, [cue], 6000, "ep", "asset", "run")
    assert all(s.text != "第1集" for s in script.segments)
    source.scenes[0].end_ms = 7000
    with pytest.raises(AppError, match="MODEL_TIMING_INVALID"):
        map_subtitles(source, [], 6000, "ep", "asset", "run")


def test_small_model_tail_is_clamped_with_original_evidence_not_a_review_verdict():
    source = draft()
    source.scenes[0].end_ms = 6200
    source.segments[0].end_ms = 6200
    script = map_subtitles(source, [], 6000, "ep", "asset", "run")
    assert script.scenes[0].end_ms == 6000 and script.segments[0].end_ms == 6000
    assert script.warnings and not script.review_issues
    assert all(s.verification.status == "unverified" for s in script.segments)


def test_unmatched_dialogue_subtitle_is_retained_with_unknown_speaker():
    caption = Evidence(
        kind="subtitle",
        start_ms=1200,
        end_ms=2200,
        text="模型漏掉的真实字幕",
        metadata={"subtitle_kind": "dialogue_subtitle"},
    )
    script = map_subtitles(draft(), [caption], 6000, "ep", "asset", "run")
    unmatched = next(s for s in script.segments if s.text == caption.text)
    assert unmatched.character_id is None
    assert unmatched.evidence_ids == [caption.id]


def test_brief_ocr_flicker_collapses_to_observed_stable_caption_with_all_evidence():
    source = draft()
    source.segments[0].text = "公务簿册也已备好"
    captions = [
        Evidence(
            kind="subtitle", start_ms=a, end_ms=b, text=t, metadata={"subtitle_kind": "dialogue_subtitle"}
        )
        for a, b, t in [
            (1000, 1500, "公务簿册也已备好"),
            (1500, 2000, "公务簿册也包备好"),
            (2000, 2500, "公务簿册也已备好"),
        ]
    ]
    script = map_subtitles(source, captions, 6000, "ep", "asset", "run")
    assert len(script.segments) == 1
    assert script.segments[0].text == "公务簿册也已备好"
    assert (script.segments[0].start_ms, script.segments[0].end_ms) == (1000, 2500)
    assert {c.id for c in captions} <= set(script.segments[0].evidence_ids)
    assert all(c.id in {e.id for e in script.evidence} for c in captions)


def test_single_character_caption_is_not_lost_and_unmatched_ocr_noise_is_not_dialogue():
    source = draft()
    source.segments[0].text = "是"
    captions = [
        Evidence(
            kind="subtitle",
            start_ms=1000,
            end_ms=1500,
            text="是",
            metadata={"source": "burned_in_ocr", "subtitle_kind": "overlay"},
        ),
        Evidence(
            kind="subtitle",
            start_ms=4000,
            end_ms=4500,
            text="ouRiJhe",
            metadata={"source": "burned_in_ocr", "subtitle_kind": "dialogue_subtitle"},
        ),
    ]
    script = map_subtitles(source, captions, 6000, "ep", "asset", "run")
    assert [s.text for s in script.segments] == ["是"]
    assert all(c.id in {e.id for e in script.evidence} for c in captions)
