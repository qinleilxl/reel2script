import json
import pytest
from pathlib import Path
from app.schemas.script import Draft, Evidence
from app.verification.engine import verify
from app.errors import AppError
from app.pipelines.normalize import merge_drafts


def draft(text="你竟然来了。", start=1000, end=3000):
    raw = json.loads(Path("tests/fixtures/omni.synthetic.json").read_text())
    raw["segments"][0].update(text=text, start_ms=start, end_ms=end)
    return Draft.model_validate(raw)


def ev(text="你竟然来了。", kind="asr", start=1000, end=3000, **meta):
    return Evidence(kind=kind, text=text, start_ms=start, end_ms=end, model="synthetic-test", metadata=meta)


def run(d, asr=(), vad=(), sub=(), has_audio=True):
    return verify(d, list(asr), list(vad), list(sub), 6000, "ep", "asset", "run", has_audio, sampling_rate=0)


def test_exact_text_aligns_and_preserves_original():
    result = run(draft(start=0, end=1500), [ev(start=1000, end=3000)])
    s = result.segments[0]
    assert s.verification.status == "auto_corrected" and s.start_ms == 1000
    assert s.original_text == "你竟然来了。"
    assert s.verification.automatic_resolution["before"]["start_ms"] == 0
    assert s.verification.automatic_resolution["rule_version"]


def test_jingran_juran_no_vote():
    result = run(draft(), [ev("你居然来了。")])
    assert result.segments[0].text == "你竟然来了。"
    assert result.segments[0].verification.status == "needs_review"
    assert any(i.kind == "dialogue_text_mismatch" for i in result.review_issues)


def test_audio_subtitle_safe_correction_and_sensitive_escalation():
    result = run(
        draft(),
        [ev("你居然来了。")],
        sub=[ev("你居然来了。", kind="subtitle", subtitle_kind="dialogue_subtitle", reliable=True)],
    )
    assert result.segments[0].text == "你居然来了。"
    assert result.segments[0].verification.status == "auto_corrected"
    result = run(
        draft("我没有来。"),
        [ev("我已经来了。")],
        sub=[ev("我已经来了。", kind="subtitle", subtitle_kind="dialogue_subtitle", reliable=True)],
    )
    assert result.segments[0].text == "我没有来。"
    assert result.segments[0].verification.status == "needs_review"


def test_missing_asr_creates_unknown_candidate_not_confirmed_fact():
    result = run(draft(), [ev(), ev("合成遗漏句", start=4000, end=5000)])
    assert len(result.segments) == 2
    assert result.segments[1].character_id is None
    assert result.segments[1].original_text == ""
    assert result.segments[1].verification.status == "needs_review"


def test_vad_is_only_clue_and_partial_coverage():
    result = run(draft(), [ev()], vad=[ev("", kind="vad", start=1000, end=5000)])
    issues = [i for i in result.review_issues if i.kind == "possible_missing_dialogue"]
    assert issues[0].start_ms == 3000 and issues[0].segment_ids == []
    assert len(result.segments) == 1


def test_no_audio_never_validates_dialogue():
    result = run(draft(), has_audio=False)
    assert result.segments[0].verification.status == "needs_review"
    assert result.warnings


def test_overlap_keeps_both_intervals_unknown_speakers():
    raw = draft().model_dump()
    raw["segments"].append({**raw["segments"][0], "id": "s2", "text": "另一人说话"})
    result = run(Draft.model_validate(raw), [ev(), ev("另一人说话")])
    assert len(result.segments) == 2
    assert all(s.start_ms == 1000 and s.end_ms == 3000 for s in result.segments)
    assert all(s.character_id is None for s in result.segments)


def test_split_merge_supported():
    result = run(
        draft("你好欢迎来到这里"),
        [ev("你好", start=1000, end=1500), ev("欢迎来到这里", start=1500, end=3000)],
    )
    assert len(result.segments) == 1 and len(result.segments[0].evidence_ids) == 3
    assert result.segments[0].verification.status == "auto_verified"


def test_high_risk_visual_and_inference():
    raw = draft("女子掌掴男子").model_dump()
    raw["segments"][0].update(type="action", evidence_modalities=["visual"])
    result = run(Draft.model_validate(raw))
    assert any(i.kind == "high_risk_visual" for i in result.review_issues)
    raw["segments"][0]["text"] = "她心想一定是他"
    assert run(Draft.model_validate(raw)).segments[0].type == "inference_note"


def test_two_models_agree_still_enters_blind_audit_pool():
    result = verify(draft(), [ev()], [], [], 6000, "ep", "asset", "run", sampling_rate=1)
    assert any(i.kind == "blind_audit_sample" for i in result.review_issues)


@pytest.mark.parametrize("kind", ["action", "dialogue"])
def test_small_model_tail_overrun_preserves_original_and_always_requires_review(kind):
    # Synthetic 75s estimate for a 74.667s clip reproduces the real failure geometry.
    raw = draft().model_dump()
    raw["scenes"][0]["end_ms"] = 75000
    raw["segments"][0].update(
        type=kind,
        start_ms=71080,
        end_ms=75000,
        evidence_modalities=["visual"] if kind == "action" else ["audio"],
    )
    original = Draft.model_validate(raw)
    merged = merge_drafts([(original, 0)], 74667)
    asr = [ev(start=71080, end=74600)] if kind == "dialogue" else []
    result = verify(merged, asr, [], [], 74667, "ep", "asset", "run", sampling_rate=0)
    segment = result.segments[0]
    evidence = next(e for e in result.evidence if e.kind == "omni")
    assert original.segments[0].end_ms == merged.segments[0].end_ms == 75000
    assert segment.end_ms <= 74667 and segment.text == original.segments[0].text
    assert segment.verification.status == "needs_review"
    assert segment.verification.requires_human_review
    assert segment.verification.automatic_resolution["before"]["end_ms"] == 75000
    assert evidence.metadata["model_original_interval"]["end_ms"] == 75000
    assert evidence.metadata["media_duration_ms"] == 74667
    assert any(i.kind == "model_timing_out_of_bounds" for i in result.review_issues)
    assert result.warnings


@pytest.mark.parametrize("start,end", [(1000, 6501), (6000, 6100)])
def test_large_or_entirely_outside_model_intervals_fail_with_specific_error(start, end):
    raw = draft().model_dump()
    raw["scenes"][0]["end_ms"] = end
    raw["segments"][0].update(start_ms=start, end_ms=end)
    with pytest.raises(AppError) as caught:
        merge_drafts([(Draft.model_validate(raw), 0)], 6000)
    assert caught.value.code == "MODEL_TIMING_INVALID"


def test_external_evidence_is_never_clamped_as_model_rounding():
    with pytest.raises(AppError) as caught:
        run(draft(), [ev(start=1000, end=6001)])
    assert caught.value.code == "MODEL_TIMING_INVALID"


def test_asr_multi_role_sentence_never_confirms_individual_speakers():
    raw = draft("合成前半句", start=1000, end=2000).model_dump()
    raw["characters"].append({"id": "c2", "name": "另一测试人物"})
    raw["segments"].append(
        {
            **raw["segments"][0],
            "id": "s2",
            "character_id": "c2",
            "text": "合成后半句",
            "start_ms": 2000,
            "end_ms": 3000,
        }
    )
    result = run(Draft.model_validate(raw), [ev("合成前半句合成后半句")])
    assert all(s.verification.status == "needs_review" for s in result.segments)
    assert sum(i.kind == "asr_merged_speaker_turns" for i in result.review_issues) == 2
    assert next(e for e in result.evidence if e.kind == "asr").metadata["alignment"]["spans_multiple_turns"]
