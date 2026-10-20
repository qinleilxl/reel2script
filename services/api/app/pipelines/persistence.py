"""The single mutable current draft; legacy snapshots are read only migration inputs."""

from sqlalchemy import select
from app.errors import AppError
from app.models import tables as t
from app.schemas.script import Script, Character, Evidence
from app.verification.engine import summarize


def current_record(db, episode):
    return db.scalar(select(t.CurrentScript).where(t.CurrentScript.episode_id == episode.id))


def canonical_character(db, project_id, character_id):
    seen = set()
    while character_id:
        if character_id in seen:
            raise AppError("CHARACTER_MERGE_CYCLE", "角色合并关系异常，请检查角色库", 409)
        seen.add(character_id)
        row = db.get(t.Character, character_id)
        if not row or row.project_id != project_id:
            raise AppError("INVALID_CHARACTER", "角色不属于当前项目", 422)
        if not row.merged_into_id:
            return row
        character_id = row.merged_into_id


def project_characters(db, script, project_id):
    """Names are resolved from the project catalog; original claims remain in evidence."""
    people = {
        row.id: row for row in db.scalars(select(t.Character).where(t.Character.project_id == project_id))
    }
    result, redirects = {}, {}
    for original in script.characters:
        row = canonical_character(db, project_id, original.id) if original.id in people else None
        if row and row.deleted_at:
            redirects[original.id] = None
            continue
        person = (
            Character(id=row.id, name=row.display_name, aliases=row.aliases_json, description=row.description)
            if row
            else original
        )
        redirects[original.id] = person.id
        result[person.id] = person
    for segment in script.segments:
        if segment.character_id:
            segment.character_id = redirects.get(segment.character_id, segment.character_id)
    script.characters = list(result.values())
    return script


def current_script(db, episode):
    row = current_record(db, episode)
    if row:
        script = Script.model_validate(row.snapshot)
        script.version_id, script.revision = row.id, row.revision
    else:
        # Imported pre-migration fixtures and old in-flight tasks; no GET writes.
        old = db.get(t.ScriptVersion, episode.current_version_id) if episode.current_version_id else None
        if not old or old.episode_id != episode.id:
            return None
        script = Script.model_validate(old.snapshot)
    return project_characters(db, script, episode.project_id)


def counts_for(script):
    dialogue = [s for s in script.segments if s.type == "dialogue"]
    counts = {c.id: 0 for c in script.characters}
    unknown = {c.id for c in script.characters if "未知" in c.name or "待确认" in c.name}
    issues = {sid for i in script.review_issues if i.status != "resolved" for sid in i.segment_ids}
    for segment in dialogue:
        if segment.character_id:
            counts[segment.character_id] = counts.get(segment.character_id, 0) + 1
    return {
        "dialogue_count": len(dialogue),
        "pending_count": sum(
            s.verification.status != "human_verified"
            and (
                not s.character_id
                or s.character_id in unknown
                or s.delivery == "unknown"
                or s.verification.requires_human_review
                or s.id in issues
            )
            for s in dialogue
        ),
        "confirmed_count": sum(s.verification.status == "human_verified" for s in dialogue),
        "character_counts": counts,
    }


def touch_project(db, episode):
    stamp = t.now()
    episode.updated_at, episode.review_completed_at = stamp, None
    project = db.get(t.Project, episode.project_id)
    if project:
        project.updated_at = stamp


def write_current(db, episode, script, author):
    if episode.deleted_at:
        raise AppError("NOT_FOUND", "剧集已删除", 404)
    for person in script.characters:
        existing = db.get(t.Character, person.id)
        if existing and existing.project_id != episode.project_id:
            raise AppError("INVALID_CHARACTER", "生成结果包含其他项目角色", 422)
        if not existing:
            db.add(
                t.Character(
                    id=person.id,
                    project_id=episode.project_id,
                    display_name=person.name,
                    aliases_json=person.aliases,
                    description=person.description,
                    source_run_id=script.run_id,
                    source_type="model",
                )
            )
    db.flush()
    project_characters(db, script, episode.project_id)
    for segment in script.segments:
        # Old raw schema field only: it never controls writes or publication.
        segment.human_locked = False
    summarize(script)
    Script.model_validate(script.model_dump())
    row = current_record(db, episode)
    if row is None:
        row = t.CurrentScript(
            id=t.uid(),
            episode_id=episode.id,
            source_run_id=script.run_id,
            revision=1,
            updated_by=author,
            snapshot={},
        )
        db.add(row)
    else:
        row.revision += 1
    script.version_id, script.revision = row.id, row.revision
    row.snapshot = script.model_dump()
    row.source_run_id, row.updated_by, row.updated_at = script.run_id, author, t.now()
    for key, value in counts_for(script).items():
        setattr(row, key, value)
    episode.current_script_id = row.id
    episode.current_version_id = None
    episode.state = "ready"
    touch_project(db, episode)
    db.flush()
    return row


def regeneration_range(script, begin, end):
    while True:
        overlaps = [s for s in script.segments if s.start_ms < end and s.end_ms > begin]
        expanded = (min([begin, *(s.start_ms for s in overlaps)]), max([end, *(s.end_ms for s in overlaps)]))
        if expanded == (begin, end):
            return begin, end, overlaps
        begin, end = expanded


def replace_range(current, replacement, begin, end):
    """Explicit regeneration replaces all intersecting entries, including manual edits."""
    start, finish, _ = regeneration_range(current, begin, end)
    if (start, finish) != (begin, end):
        raise AppError("REGENERATION_RANGE_CHANGED", "相交条目的范围已变化，请重新确认完整替换范围", 409)
    if any(s.start_ms < begin or s.end_ms > end for s in replacement.segments):
        raise AppError("MODEL_TIMING_INVALID", "生成内容超出已确认的替换区间，本次未写入当前稿", 422)
    kept = [s.model_copy(deep=True) for s in current.segments if s.end_ms <= begin or s.start_ms >= end]
    preserved_scenes, partitions = [], []
    for original in current.scenes:
        if original.end_ms <= begin or original.start_ms >= end:
            preserved_scenes.append(original.model_copy(deep=True))
            continue
        parts = []
        if original.start_ms < begin:
            parts.append(original.model_copy(deep=True, update={"end_ms": begin}))
        if original.end_ms > end:
            parts.append(
                original.model_copy(
                    deep=True,
                    update={
                        "id": t.uid() if parts else original.id,
                        "start_ms": end,
                    },
                )
            )
        for part in parts:
            for segment in kept:
                if (
                    segment.scene_id == original.id
                    and part.start_ms <= segment.start_ms < segment.end_ms <= part.end_ms
                ):
                    segment.scene_id = part.id
        preserved_scenes.extend(parts)
        if parts:
            partitions.append(
                Evidence(
                    kind="media_metadata",
                    start_ms=original.start_ms,
                    end_ms=original.end_ms,
                    metadata={
                        "operation": "range_scene_partition",
                        "source_scene": original.model_dump(),
                        "range": [begin, end],
                        "parts": [part.model_dump() for part in parts],
                    },
                )
            )
    scene_ids, generated_scenes = {}, []
    preserved_ids = {s.id for s in preserved_scenes}
    for original in replacement.scenes:
        start, finish = max(begin, original.start_ms), min(end, original.end_ms)
        if start >= finish:
            raise AppError("MODEL_TIMING_INVALID", "生成场次超出已确认的替换区间，本次未写入当前稿", 422)
        scene_id = t.uid() if original.id in preserved_ids else original.id
        scene_ids[original.id] = scene_id
        generated = original.model_copy(
            deep=True, update={"id": scene_id, "start_ms": start, "end_ms": finish}
        )
        generated_scenes.append(generated)
        if (start, finish) != (original.start_ms, original.end_ms):
            partitions.append(
                Evidence(
                    kind="media_metadata",
                    start_ms=original.start_ms,
                    end_ms=original.end_ms,
                    metadata={
                        "operation": "range_scene_clip",
                        "source_scene": original.model_dump(),
                        "range": [begin, end],
                        "after": generated.model_dump(),
                    },
                )
            )
    for segment in replacement.segments:
        segment.scene_id = scene_ids[segment.scene_id]
    replacement.segments = sorted([*kept, *replacement.segments], key=lambda s: (s.start_ms, s.end_ms))
    ids = {s.id for s in replacement.segments}
    replacement.scenes = [*preserved_scenes, *generated_scenes]
    replacement.scenes.sort(key=lambda s: (s.start_ms, s.index))
    for index, scene in enumerate(replacement.scenes, 1):
        scene.index = index
    replacement.characters = list({c.id: c for c in [*replacement.characters, *current.characters]}.values())
    replacement.evidence = list(
        {e.id: e for e in [*current.evidence, *replacement.evidence, *partitions]}.values()
    )
    anchored = [
        *current.verification_summary.get("subtitle_anchored_segment_ids", []),
        *replacement.verification_summary.get("subtitle_anchored_segment_ids", []),
    ]
    replacement.verification_summary["subtitle_anchored_segment_ids"] = list(
        dict.fromkeys(sid for sid in anchored if sid in ids)
    )
    replacement.review_issues = list(
        {
            i.id: i
            for i in [*current.review_issues, *replacement.review_issues]
            if set(i.segment_ids) <= ids and (i.segment_ids or i.end_ms <= begin or i.start_ms >= end)
        }.values()
    )
    return Script.model_validate(replacement.model_dump())


def publish(db, episode, script, author="system", label=None):
    return write_current(db, episode, script, author)


def save_edit(db, episode, script, before, after, author, label):
    return write_current(db, episode, script, author)
