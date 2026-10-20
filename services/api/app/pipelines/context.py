"""Bounded current-draft context frozen when a generation intent is submitted."""

from copy import deepcopy
from sqlalchemy import select
from app.errors import AppError
from app.models import tables as t
from app.schemas.script import Draft

GENERIC_NAMES = {"下官", "我", "你", "他", "她", "大人", "男子", "女子", "未知人物", "未知人物（待确认）"}
CONTEXT_VERSION = "project-cast-2.0"


def project_context(db, episode, owner_id):
    from app.api.dependencies import project_for
    from app.pipelines.persistence import canonical_character

    project_for(db, owner_id, episode.project_id)
    prior = db.execute(
        select(
            t.Episode.id,
            t.Episode.episode_no,
            t.CurrentScript.id.label("current_id"),
            t.CurrentScript.revision,
            t.CurrentScript.snapshot["characters"].label("current_people"),
            t.ScriptVersion.id.label("legacy_id"),
            t.ScriptVersion.snapshot["characters"].label("legacy_people"),
        )
        .outerjoin(t.CurrentScript, t.CurrentScript.episode_id == t.Episode.id)
        .outerjoin(
            t.ScriptVersion,
            (t.ScriptVersion.id == t.Episode.current_version_id)
            & (t.ScriptVersion.episode_id == t.Episode.id),
        )
        .where(
            t.Episode.project_id == episode.project_id,
            t.Episode.episode_no < episode.episode_no,
            t.Episode.deleted_at.is_(None),
        )
        .order_by(t.Episode.episode_no)
    ).all()
    catalog = {
        c.id: c for c in db.scalars(select(t.Character).where(t.Character.project_id == episode.project_id))
    }
    people, history, sources = {}, [], []
    for row in prior:
        originals = row.current_people if row.current_id else row.legacy_people
        if not row.current_id and not row.legacy_id:
            continue
        sources.append(
            {
                "episode_no": row.episode_no,
                "current_script_id": row.current_id,
                "revision": row.revision,
                "legacy_source_id": row.legacy_id if not row.current_id else None,
            }
        )
        for original in originals if isinstance(originals, list) else []:
            person = deepcopy(original)
            if person.get("id") in catalog:
                canonical = canonical_character(db, episode.project_id, person["id"])
                if canonical.deleted_at:
                    continue
                person.update(
                    id=canonical.id,
                    name=canonical.display_name,
                    aliases=canonical.aliases_json,
                    description=canonical.description,
                )
            name = person.get("name", "")
            if name and name not in GENERIC_NAMES and "未知" not in name and "待确认" not in name:
                people[person["id"]] = person
    for person in catalog.values():
        if person.source_type == "manual" and not person.merged_into_id and not person.deleted_at:
            people[person.id] = {
                "id": person.id,
                "name": person.display_name,
                "aliases": person.aliases_json,
                "description": person.description,
            }
    available = [row for row in prior if row.current_id or row.legacy_id]
    for previous in available[-3:]:
        if previous.current_id:
            source = db.scalar(
                select(t.CurrentScript.snapshot).where(t.CurrentScript.id == previous.current_id)
            )
        else:
            source = db.get(t.ScriptVersion, previous.legacy_id).snapshot
        names = {}
        for character in source.get("characters", []):
            role = catalog.get(character["id"])
            if role:
                role = canonical_character(db, episode.project_id, role.id)
                names[character["id"]] = None if role.deleted_at else role.display_name
            else:
                names[character["id"]] = character["name"]
        history.append(
            {
                "episode_no": previous.episode_no,
                "current_script_id": previous.current_id,
                "revision": previous.revision,
                "scenes": [
                    {"heading": scene["heading"], "summary": scene.get("summary", "")[:300]}
                    for scene in source.get("scenes", [])[-2:]
                ],
                "closing_lines": [
                    {
                        "speaker": names.get(segment.get("character_id")),
                        "text": segment["text"][:350],
                        "type": segment["type"],
                        "delivery": segment.get("delivery", "spoken"),
                    }
                    for segment in source.get("segments", [])
                    if segment["type"] in ("dialogue", "action")
                ][-12:],
            }
        )
    cast = [
        {
            "id": p["id"],
            "name": p["name"][:200],
            "aliases": [a[:100] for a in p.get("aliases", []) if a not in GENERIC_NAMES][:12],
            "description": p.get("description", "")[:350],
        }
        for p in list(people.values())[:50]
    ]
    return {
        "version": CONTEXT_VERSION,
        "characters": cast,
        "earlier_episodes": history,
        "cast_sources": sources,
    }


def contextualize(draft: Draft, context: dict) -> Draft:
    """Only exact non-ambiguous model-reported identities/aliases can resolve a name.

    Generic self-address such as 下官 can never identify a person on its own.
    Descriptive visual matching is the provider's task, not a heuristic rename here.
    """
    draft = draft.model_copy(deep=True)
    known = context.get("characters", [])
    by_id = {c["id"]: c for c in known}
    labels = {}
    for c in known:
        for label in [c["name"], *c.get("aliases", [])]:
            if label not in GENERIC_NAMES:
                labels.setdefault(label, set()).add(c["id"])
    ids, people = {}, {}
    for c in draft.characters:
        original_id = c.id
        matches = labels.get(c.name, set())
        target = by_id.get(c.id)
        if target and matches and c.id not in matches:
            raise AppError(
                "MODEL_IDENTITY_CONFLICT", "模型返回的人物姓名与前文身份冲突；原响应保留，请核对", 422
            )
        if not target and len(matches) == 1:
            target = by_id[next(iter(matches))]
        if target:
            c.name, c.id = target["name"], target["id"]
            c.aliases = list(dict.fromkeys([*target.get("aliases", []), *c.aliases]))
        elif c.name in GENERIC_NAMES:
            c.name = "未知人物（待确认）"
        ids[original_id] = c.id
        people.setdefault(c.id, c)
    draft.characters = list(people.values())
    for segment in draft.segments:
        if segment.character_id:
            segment.character_id = ids[segment.character_id]
    return Draft.model_validate(draft.model_dump())


def chunk_context(context, parts):
    if not parts:
        return context
    result = deepcopy(context)
    result["previous_chunks"] = [
        {
            "offset_ms": offset,
            "characters": [c.model_dump() for c in draft.characters][:50],
            "closing_lines": [
                {"character_id": s.character_id, "text": s.text[:350], "type": s.type, "delivery": s.delivery}
                for s in draft.segments
                if s.type in ("dialogue", "action")
            ][-6:],
        }
        for draft, offset in parts[-2:]
    ]
    return result
