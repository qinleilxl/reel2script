from app.schemas.script import Draft, Character, Scene, uid
from app.verification.alignment import similarity, overlap
from app.errors import AppError


def chunks(duration_ms, length_ms=90000, overlap_ms=3000):
    if not 0 <= overlap_ms < length_ms:
        raise ValueError("chunk overlap must be smaller than length")
    start = 0
    while start < duration_ms:
        end = min(duration_ms, start + length_ms)
        yield start, end
        if end == duration_ms:
            break
        start = end - overlap_ms


def merge_drafts(parts, duration_ms):
    """Map local times to the playback clock; dedupe same event, never arbitrary overlaps."""
    characters, scenes, segments = [], [], []
    names = {}
    for draft, offset in parts:
        ids = {}
        for c in draft.characters:
            from app.pipelines.context import GENERIC_NAMES

            identity = (
                (offset, c.id)
                if c.name in GENERIC_NAMES or "未知" in c.name or "待确认" in c.name
                else c.name
            )
            if identity not in names:
                names[identity] = uid()
                characters.append(Character(**{**c.model_dump(), "id": names[identity]}))
            ids[c.id] = names[identity]
        scene_ids = {}
        for s in draft.scenes:
            new = Scene(
                **{
                    **s.model_dump(),
                    "id": uid(),
                    "index": len(scenes) + 1,
                    "start_ms": s.start_ms + offset,
                    "end_ms": s.end_ms + offset,
                }
            )
            scene_ids[s.id] = new.id
            scenes.append(new)
        previous_segments = tuple(segments)
        for s in draft.segments:
            row = s.model_copy(
                update={
                    "id": uid(),
                    "scene_id": scene_ids[s.scene_id],
                    "character_id": ids.get(s.character_id),
                    "start_ms": s.start_ms + offset,
                    "end_ms": s.end_ms + offset,
                }
            )
            # Small estimated tail overruns are audited by verify against the actual media end.
            # Keep the original interval here; never discard or silently truncate model evidence.
            if row.start_ms >= duration_ms or row.end_ms > duration_ms + 500:
                raise AppError(
                    "MODEL_TIMING_INVALID",
                    "识读片段时间明显超出视频时长，本次未写入当前稿；原始响应已保留，请检查素材或明确重试",
                    502,
                    True,
                )
            duplicate = next(
                (
                    old
                    for old in previous_segments
                    if old.type == row.type
                    and old.delivery == row.delivery
                    and old.delivery != "unknown"
                    and row.character_id is not None
                    and old.character_id == row.character_id
                    and not old.speaker_uncertain
                    and not row.speaker_uncertain
                    and overlap(old, row) / max(1, min(old.end_ms - old.start_ms, row.end_ms - row.start_ms))
                    > 0.65
                    and similarity(old.text, row.text) > 0.95
                ),
                None,
            )
            if duplicate is None:
                segments.append(row)
    return Draft(
        characters=characters, scenes=scenes, segments=sorted(segments, key=lambda s: (s.start_ms, s.end_ms))
    )
