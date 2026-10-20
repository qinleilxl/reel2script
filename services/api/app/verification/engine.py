import hashlib
import re
from collections import Counter
from app.schemas.script import Draft, Evidence, Segment, Verification, ReviewIssue, Script, Scene, uid
from app.verification.alignment import align, normalize, overlap, ALGORITHM_VERSION
from app.errors import AppError

RULE_VERSION = "verifier-1.1.0"
HIGH_IMPACT = re.compile(r"掌掴|扇.*巴掌|掐|刺|杀|伤害|交换|递.*(?:药|钥匙|合同)|身份|血|枪|刀|坠|自杀")
SENSITIVE = re.compile(
    r"不|没|别|无|非|未|死|杀|元|万|亿|\d|钱|父|母|爸|妈|哥|姐|弟|妹|身份|女儿|儿子|医生|律师|合同|怀孕"
)
INFERRED = re.compile(r"心想|内心|心中暗|他认为|她认为|想必|一定是|意识到")


def summarize(script):
    if script.workflow_mode == "subtitle_timeline":
        script.verification_summary = {
            **script.verification_summary,
            "enabled": False,
            "mode": "subtitle_timeline",
            "total_segments": len(script.segments),
            "unresolved_issues": sum(i.status != "resolved" for i in script.review_issues),
        }
        return script
    counts = Counter(s.verification.status for s in script.segments)
    total = len(script.segments)
    script.verification_summary = {
        "total_segments": total,
        **{
            k: counts[k]
            for k in ["auto_verified", "auto_corrected", "needs_review", "unverified", "human_verified"]
        },
        "auto_handled_ratio": (counts["auto_verified"] + counts["auto_corrected"]) / total if total else 0,
        "has_unresolved_high_risk_issue": any(
            i.severity == "high" and i.status != "resolved" for i in script.review_issues
        ),
        "unresolved_issues": sum(i.status != "resolved" for i in script.review_issues),
        "rule_version": RULE_VERSION,
        "alignment_version": ALGORITHM_VERSION,
    }
    return script


def issue(script, kind, segment=None, evidence=(), severity="medium", start=None, end=None):
    item = ReviewIssue(
        kind=kind,
        severity=severity,
        start_ms=segment.start_ms if segment else start,
        end_ms=segment.end_ms if segment else end,
        segment_ids=[segment.id] if segment else [],
        evidence_ids=[e.id for e in evidence],
        candidates=[{"source": e.kind, "text": e.text, "evidence_id": e.id} for e in evidence if e.text],
    )
    script.review_issues.append(item)
    if segment:
        segment.verification.status = "needs_review"
        segment.verification.requires_human_review = True
        if kind not in segment.verification.reasons:
            segment.verification.reasons.append(kind)
    return item


def corrected(segment, before, reason):
    after = {"text": segment.text, "start_ms": segment.start_ms, "end_ms": segment.end_ms}
    segment.verification = Verification(
        status="auto_corrected",
        reasons=[reason],
        automatic_resolution={"before": before, "after": after, "rule_version": RULE_VERSION},
    )


def word_bounds(evidence, start_char, end_char):
    cursor = 0
    start, end = None, None
    for item in evidence:
        for word in item.metadata.get("words") or []:
            size = len(normalize(word.get("text", "")))
            if not size:
                continue
            if cursor == start_char:
                start = word["begin_time"]
            cursor += size
            if cursor == end_char:
                end = word["end_time"]
    return (start, end) if start is not None and end is not None and start < end else None


def expand_scenes(script):
    for scene in script.scenes:
        members = [s for s in script.segments if s.scene_id == scene.id]
        if members:
            scene.start_ms = min(scene.start_ms, *(s.start_ms for s in members))
            scene.end_ms = max(scene.end_ms, *(s.end_ms for s in members))


def uncovered(start, end, intervals, min_gap=300):
    cursor = start
    gaps = []
    for interval in sorted(intervals, key=lambda x: x.start_ms):
        if interval.end_ms <= cursor or interval.start_ms >= end:
            continue
        if interval.start_ms - cursor >= min_gap:
            gaps.append((cursor, interval.start_ms))
        cursor = max(cursor, interval.end_ms)
    if end - cursor >= min_gap:
        gaps.append((cursor, end))
    return gaps


def verify(
    draft: Draft,
    asr: list[Evidence],
    vad: list[Evidence],
    subtitles: list[Evidence],
    duration_ms,
    episode_id,
    media_asset_id,
    run_id,
    has_audio=True,
    sampling_rate=0.1,
):
    draft = draft.model_copy(deep=True)
    corrections = []
    boundary_adjustments = {}
    # Model timestamps are estimates. A <=500ms tail overrun can be bounded using ffprobe,
    # but its factual content still needs a person: preserve original bounds and force review.
    for row in draft.segments:
        if row.start_ms < duration_ms < row.end_ms <= duration_ms + 500:
            boundary_adjustments[row.id] = {"text": row.text, "start_ms": row.start_ms, "end_ms": row.end_ms}
            row.end_ms = duration_ms
            corrections.append(
                f"model_tail_boundary: {row.id} end_ms "
                f"{boundary_adjustments[row.id]['end_ms']}→{duration_ms}; "
                f"requires_human_review=true; rule={RULE_VERSION}"
            )
    # Empty scene envelopes may now be brought inside the actual media extent as well.
    for scene in draft.scenes:
        if duration_ms < scene.end_ms <= duration_ms + 500 and all(
            s.end_ms <= duration_ms for s in draft.segments if s.scene_id == scene.id
        ):
            corrections.append(
                f"scene_envelope_rounding: {scene.id} end_ms {scene.end_ms}→{duration_ms}; rule={RULE_VERSION}"
            )
            scene.end_ms = duration_ms
    # Check against ffprobe, never trust a model self-reported duration. No silent content clamping.
    for item in [*draft.scenes, *draft.segments, *asr, *vad, *subtitles]:
        if item.end_ms > duration_ms:
            raise AppError(
                "MODEL_TIMING_INVALID",
                "模型或证据时间明显超出视频时长，请缩短分析片段后重试；原始结果已保留",
                502,
                True,
            )
    script = Script(
        episode_id=episode_id,
        media_asset_id=media_asset_id,
        run_id=run_id,
        duration_ms=duration_ms,
        characters=draft.characters,
        scenes=draft.scenes,
        segments=[],
        evidence=[*asr, *vad, *subtitles],
        warnings=corrections,
    )
    originals = {}
    for row in draft.segments:
        ev = Evidence(
            kind="omni",
            model="",
            start_ms=row.start_ms,
            end_ms=row.end_ms,
            text=row.text,
            metadata={
                "modalities": row.evidence_modalities,
                "uncertainty_notes": row.uncertainty_notes,
                "speaker_evidence": row.speaker_evidence,
                "speaker_uncertain": row.speaker_uncertain,
                "delivery": row.delivery,
                "delivery_evidence": row.delivery_evidence,
            },
        )
        if row.id in boundary_adjustments:
            ev.metadata["model_original_interval"] = boundary_adjustments[row.id]
            ev.metadata["media_duration_ms"] = duration_ms
        script.evidence.append(ev)
        segment = Segment(
            **row.model_dump(
                exclude={
                    "evidence_modalities",
                    "uncertainty_notes",
                    "verification_status",
                    "speaker_evidence",
                    "speaker_uncertain",
                    "delivery_evidence",
                }
            ),
            original_text=row.text,
            evidence_ids=[ev.id],
        )
        script.segments.append(segment)
        originals[segment.id] = ev

    dialogue = [s for s in script.segments if s.type in ("dialogue", "narration")]
    used_asr, matched = set(), set()
    for left, right, feature, sim, iou in align(dialogue, asr):
        used_asr.update(e.id for e in right)
        joined_asr = "".join(e.text for e in right)
        joined_omni = "".join(s.text for s in left)
        exact = normalize(joined_asr) == normalize(joined_omni)
        total_chars = max(1, sum(len(normalize(s.text)) for s in left))
        group_start, group_end = min(e.start_ms for e in right), max(e.end_ms for e in right)
        consumed_chars = 0
        multiple_turns = len(left) > 1 and len({s.character_id for s in left if s.character_id}) > 1
        for segment in left:
            matched.add(segment.id)
            before = {"text": segment.text, "start_ms": segment.start_ms, "end_ms": segment.end_ms}
            segment.evidence_ids.extend(e.id for e in right)
            for e in right:
                e.metadata = {
                    **e.metadata,
                    "alignment": {
                        "algorithm_version": ALGORITHM_VERSION,
                        "match_score": feature,
                        "text_similarity": sim,
                        "time_iou": iou,
                        "omni_segment_ids": [s.id for s in left],
                        "spans_multiple_turns": multiple_turns,
                    },
                }
            # Text-equivalent split/merge groups use ASR boundaries, interpolated subranges remain estimated.
            if exact:
                if len(left) == 1:
                    segment.start_ms, segment.end_ms = group_start, group_end
                    segment.timing_quality = "aligned"
                else:
                    next_char = consumed_chars + len(normalize(segment.text))
                    bounds = word_bounds(right, consumed_chars, next_char)
                    if bounds:
                        segment.start_ms, segment.end_ms = bounds
                        segment.timing_quality = "aligned"
                    else:
                        segment.start_ms = group_start + round(
                            (group_end - group_start) * consumed_chars / total_chars
                        )
                        segment.end_ms = group_start + round(
                            (group_end - group_start) * next_char / total_chars
                        )
                        segment.timing_quality = "estimated"
                    consumed_chars = next_char
                    if segment.end_ms <= segment.start_ms:
                        raise ValueError("分句估计区间无效")
                drift = max(
                    abs(segment.start_ms - before["start_ms"]), abs(segment.end_ms - before["end_ms"])
                )
                if drift > 500:
                    corrected(segment, before, "asr_time_alignment")
                else:
                    segment.verification = Verification(
                        status="auto_verified", reasons=["omni_asr_text_agreement"]
                    )
                if len(left) > 1 and segment.timing_quality == "estimated":
                    issue(script, "split_sentence_timing_estimated", segment, right)
            else:
                cues = [
                    s
                    for s in subtitles
                    if s.metadata.get("subtitle_kind") == "dialogue_subtitle"
                    and s.metadata.get("reliable")
                    and any(overlap(s, a) > 0 for a in right)
                ]
                segment.evidence_ids.extend(e.id for e in cues if e.id not in segment.evidence_ids)
                # OCR may corroborate audio but never substitutes for it. No blind vote on sensitive terms.
                safe = not SENSITIVE.search(joined_omni + joined_asr) and not any(
                    c.name and (c.name in joined_asr or c.name in joined_omni) for c in script.characters
                )
                agreement = any(normalize(c.text) == normalize(joined_asr) for c in cues)
                if len(left) == 1 and len(right) == 1 and agreement and safe and feature >= 0.45:
                    segment.text = joined_asr
                    segment.start_ms, segment.end_ms = group_start, group_end
                    segment.timing_quality = "aligned"
                    corrected(segment, before, "asr_subtitle_agreement")
                else:
                    issue(
                        script,
                        "dialogue_text_mismatch",
                        segment,
                        [originals[segment.id], *right, *cues],
                        "high" if not safe else "medium",
                    )
            # Subtitles in conflict with real audio are visible, never silently used as source truth.
            for cue in subtitles:
                if cue.metadata.get("subtitle_kind") == "dialogue_subtitle" and any(
                    overlap(cue, a) > 0 for a in right
                ):
                    if cue.id not in segment.evidence_ids:
                        segment.evidence_ids.append(cue.id)
                    if cue.metadata.get("reliable") and normalize(cue.text) not in normalize(joined_asr):
                        issue(script, "subtitle_audio_mismatch", segment, [*right, cue])
            if any(overlap(a, b) > 100 for a in right for b in asr if a.id != b.id):
                segment.character_id = None
                issue(script, "overlapping_speakers_unknown", segment, right, "high")
            if multiple_turns and len(right) == 1:
                issue(script, "asr_merged_speaker_turns", segment, right, "high")

    for segment in dialogue:
        if segment.id not in matched:
            issue(
                script,
                "unsupported_dialogue" if has_audio else "no_audio_dialogue",
                segment,
                [originals[segment.id]],
                "high",
            )
        elif segment.character_id is None and segment.type == "dialogue":
            issue(script, "unknown_character", segment, [originals[segment.id]])
    for utterance in asr:
        if utterance.id in used_asr:
            continue
        scene = next((s for s in script.scenes if s.start_ms <= utterance.start_ms < s.end_ms), None)
        if scene is None:
            scene = Scene(
                id=uid(),
                index=len(script.scenes) + 1,
                start_ms=utterance.start_ms,
                end_ms=utterance.end_ms,
                heading="UNKNOWN",
                summary="ASR 发现初稿遗漏的原声候选；场次待确认",
            )
            script.scenes.append(scene)
        candidate = Segment(
            id=uid(),
            scene_id=scene.id,
            type="dialogue",
            start_ms=utterance.start_ms,
            end_ms=utterance.end_ms,
            text=utterance.text,
            original_text="",
            timing_quality="aligned",
            evidence_ids=[utterance.id],
        )
        script.segments.append(candidate)
        issue(script, "possibly_missing_in_omni", candidate, [utterance], "high")

    for interval in vad:
        if interval.metadata.get("likely_music"):
            continue
        for start, end in uncovered(interval.start_ms, interval.end_ms, asr):
            issue(script, "possible_missing_dialogue", None, [interval], "high", start, end)
    for segment in script.segments:
        ev = originals.get(segment.id)
        if segment.type == "action":
            if INFERRED.search(segment.text):
                before = {"text": segment.text, "start_ms": segment.start_ms, "end_ms": segment.end_ms}
                segment.type = "inference_note"
                corrected(segment, before, "inference_moved_out_of_factual_script")
            elif HIGH_IMPACT.search(segment.text) or (ev and ev.metadata.get("uncertainty_notes")):
                issue(script, "high_risk_visual", segment, [ev] if ev else [], "high")
            elif ev and "visual" in ev.metadata["modalities"]:
                segment.verification = Verification(
                    status="auto_verified", reasons=["single_visual_source_low_risk", "sampling_pool"]
                )
            else:
                issue(script, "visual_evidence_missing", segment, [ev] if ev else [])
        if (
            ev
            and ev.metadata.get("uncertainty_notes")
            and not any(segment.id in i.segment_ids for i in script.review_issues)
        ):
            issue(script, "model_uncertainty", segment, [ev])
        if segment.id in boundary_adjustments:
            previous = segment.verification.automatic_resolution
            segment.verification.automatic_resolution = {
                "before": boundary_adjustments[segment.id],
                "after": {"text": segment.text, "start_ms": segment.start_ms, "end_ms": segment.end_ms},
                "rule_version": RULE_VERSION,
                "reason": "model_tail_bounded_to_media",
                "media_duration_ms": duration_ms,
                **({"following_alignment": previous} if previous else {}),
            }
            issue(script, "model_timing_out_of_bounds", segment, [ev], "high")
        segment.verification.last_verified_run_id = run_id
        # Stable per-run blind sample; all automatic passes remain eligible.
        sample = int(hashlib.sha256(f"{run_id}:{segment.id}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        if sample < sampling_rate and segment.verification.status in ("auto_verified", "auto_corrected"):
            script.review_issues.append(
                ReviewIssue(
                    kind="blind_audit_sample",
                    severity="low",
                    start_ms=segment.start_ms,
                    end_ms=segment.end_ms,
                    segment_ids=[segment.id],
                    evidence_ids=segment.evidence_ids,
                )
            )
    if not has_audio:
        script.warnings.append("no_audio_track: 无音轨；独立 ASR/VAD 未执行，不代表对白已核验")
    expand_scenes(script)
    return Script.model_validate(summarize(script).model_dump())
