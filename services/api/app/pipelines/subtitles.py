"""Preserve video-read speaking turns; use uncalibrated OCR for timing anchors only."""

import re
from bisect import bisect_right
from difflib import SequenceMatcher
from app.exporters.screenplay import clean_action
from app.schemas.script import Evidence, Script, Segment, Verification, uid

MAPPING_VERSION = "subtitle-turn-anchors-2.2"


def letters(text):
    return re.sub(r"[\W_]", "", text)


def map_subtitles(draft, subtitles, duration, episode_id, asset_id, run_id):
    from app.errors import AppError
    from app.providers.ocr import classify

    draft = draft.model_copy(deep=True)
    warnings, segments, evidence = [], [], []
    for interval in [*draft.scenes, *draft.segments]:
        if interval.start_ms >= duration or interval.end_ms > duration + 500:
            raise AppError("MODEL_TIMING_INVALID", "模型时间超出实际视频范围", 422)
        if interval.end_ms > duration:
            original_end = interval.end_ms
            interval.end_ms = duration
            warnings.append(f"模型估计片尾 {original_end}ms 按实际时长 {duration}ms 截断；原始响应保留")
    source_by_id = {}
    for source in draft.segments:
        item = Evidence(
            kind="omni",
            start_ms=source.start_ms,
            end_ms=source.end_ms,
            text=source.text,
            metadata={
                "source_segment_id": source.id,
                "role": "video_subtitle_reading",
                "character_id": source.character_id,
                "evidence_modalities": source.evidence_modalities,
                "speaker_evidence": source.speaker_evidence,
                "speaker_uncertain": source.speaker_uncertain,
                "delivery": source.delivery,
                "delivery_evidence": source.delivery_evidence,
                "calibrated": False,
            },
        )
        evidence.append(item)
        source_by_id[source.id] = item.id
    cues = [
        c.model_copy(update={"end_ms": min(c.end_ms, duration)})
        for c in subtitles
        if c.start_ms < min(c.end_ms, duration)
    ]
    evidence.extend(cues)  # All OCR, including rejected noise/overlays, remains auditable.
    usable = [
        c
        for c in cues
        if c.text.strip()
        and (
            c.metadata.get("subtitle_kind") == "dialogue_subtitle"
            or (len(c.text.strip()) == 1 and classify(c.text) == "dialogue_subtitle")
        )
    ]
    dialogues = [s for s in draft.segments if s.type in ("dialogue", "narration")]
    # Normalize text once and exclude future turns before expensive fuzzy matching.
    indexed = sorted(dialogues, key=lambda s: s.start_ms)
    starts = [s.start_ms for s in indexed]
    normalized_text = {s.id: letters(s.text) for s in dialogues}
    scenes_by_id = {s.id: s for s in draft.scenes}
    anchors = {s.id: [] for s in dialogues}
    shared_cue_ids = set()
    unmatched = []
    for cue in sorted(usable, key=lambda e: (e.start_ms, e.end_ms)):
        text, choices = letters(cue.text), []
        for source in indexed[: bisect_right(starts, cue.end_ms + 2000)]:
            target = normalized_text[source.id]
            distance = max(source.start_ms - cue.end_ms, cue.start_ms - source.end_ms, 0)
            if distance > 2000 or not text or not target:
                continue
            exact = text in target or target in text
            similarity = 1.0 if exact else SequenceMatcher(None, text, target, autojunk=False).ratio()
            if not exact and (len(text) < 4 or similarity < 0.62):
                continue
            overlap = max(0, min(source.end_ms, cue.end_ms) - max(source.start_ms, cue.start_ms))
            choices.append((similarity, overlap, -distance, -abs(source.start_ms - cue.start_ms), source))
        choices.sort(key=lambda x: x[:4], reverse=True)
        # One caption may span multiple already separated speaking turns. Share
        # evidence only for distinct, non-overlapping substrings with time overlap;
        # never infer a speaker or assign the whole caption to every participant.
        contained = [
            (text.find(normalized_text[c[4].id]), c[4])
            for c in choices
            if c[1] > 0 and normalized_text[c[4].id] in text
        ]
        contained.sort(key=lambda pair: pair[0])
        shared = len(contained) > 1 and all(
            left_pos + len(normalized_text[left.id]) <= right_pos
            for (left_pos, left), (right_pos, _) in zip(contained, contained[1:])
        )
        if shared:
            shared_cue_ids.add(cue.id)
            for _, source in contained:
                anchors[source.id].append(cue)
        elif choices and not (
            len(choices) > 1
            and choices[0][:4] == choices[1][:4]
            and choices[0][4].character_id != choices[1][4].character_id
        ):
            anchors[choices[0][4].id].append(cue)
        else:
            unmatched.append(cue)
    for source in draft.segments:
        scene = scenes_by_id[source.scene_id]
        if source.type in ("onscreen_text", "inference_note"):
            continue
        if source.type == "action":
            text = clean_action(source.text)
            if not text:
                continue
            matched = []
        else:
            text, matched = source.text, anchors[source.id]
            # A real embedded text track is authoritative; uncalibrated frame OCR
            # must not replace punctuation, split paragraphs, or erase model-read text.
            reliable = [
                c
                for c in matched
                if c.metadata.get("source") == "subtitle_track"
                and c.metadata.get("reliable")
                and c.id not in shared_cue_ids
            ]
            if reliable and not any(c.id in shared_cue_ids for c in matched):
                text = "".join(c.text for c in reliable)
        # A shared caption cannot determine the internal speaker boundary. Keep
        # Omni turn times, explicitly estimated, instead of expanding both turns.
        timing_matches = [c for c in matched if c.id not in shared_cue_ids]
        start = (
            max(scene.start_ms, min(c.start_ms for c in timing_matches))
            if timing_matches
            else source.start_ms
        )
        end = min(scene.end_ms, max(c.end_ms for c in timing_matches)) if timing_matches else source.end_ms
        if end <= start:
            start, end, matched = source.start_ms, source.end_ms, []
        segments.append(
            Segment(
                id=source.id,
                scene_id=source.scene_id,
                type=source.type,
                character_id=None if source.speaker_uncertain else source.character_id,
                delivery=source.delivery,
                verification=Verification(
                    requires_human_review=source.type in ("dialogue", "narration")
                    and (source.speaker_uncertain or source.character_id is None or source.delivery == "unknown"),
                ),
                text=text,
                original_text=source.text,
                start_ms=start,
                end_ms=end,
                timing_quality="estimated",
                evidence_ids=[source_by_id[source.id], *[c.id for c in matched]],
            )
        )
    for cue in unmatched:
        is_ocr = cue.metadata.get("source") == "burned_in_ocr"
        # Unmatched OCR is evidence, not a new line of dialogue with an invented speaker.
        if is_ocr:
            continue
        scene = next((s for s in draft.scenes if s.start_ms < cue.end_ms and cue.start_ms < s.end_ms), None)
        if scene:
            segments.append(
                Segment(
                    id=uid(),
                    scene_id=scene.id,
                    type="dialogue",
                    text=cue.text,
                    original_text=cue.text,
                    start_ms=max(scene.start_ms, cue.start_ms),
                    end_ms=min(scene.end_ms, cue.end_ms),
                    evidence_ids=[cue.id],
                )
            )
    if not usable:
        warnings.append("未提取到独立对白字幕；保留Omni视频字幕识读的台词与估计时间，未自动审核")
    elif unmatched:
        warnings.append(
            f"{len(unmatched)}条字幕观察未可靠对应说话轮次，保留在来源证据，不据此猜人物或覆盖台词"
        )
    # Preserve every model speaking turn, even adjacent turns with the same ID.
    segments.sort(key=lambda s: (s.start_ms, s.end_ms, s.id))
    subtitle_ids = {e.id for e in cues} - shared_cue_ids
    anchored_result = [s.id for s in segments if subtitle_ids.intersection(s.evidence_ids)]
    return Script(
        episode_id=episode_id,
        media_asset_id=asset_id,
        duration_ms=duration,
        run_id=run_id,
        workflow_mode="subtitle_timeline",
        characters=draft.characters,
        scenes=draft.scenes,
        segments=segments,
        evidence=evidence,
        review_issues=[],
        warnings=list(dict.fromkeys(warnings)),
        verification_summary={
            "enabled": False,
            "mode": "subtitle_timeline",
            "mapping_version": MAPPING_VERSION,
            "unresolved_issues": 0,
            "subtitle_anchored_segment_ids": anchored_result,
            "text_source": "video_subtitle_reading_or_embedded_track",
        },
    )
