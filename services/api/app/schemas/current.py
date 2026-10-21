"""Public current-draft contract. Legacy snapshot and lock fields are never exposed."""

from pydantic import Field
from app.schemas.script import (
    StrictModel,
    Interval,
    Character,
    Scene,
    Evidence,
    Verification,
    ReviewIssue,
    DialogueDelivery,
)


class CurrentSegment(Interval):
    id: str
    scene_id: str
    type: str
    character_id: str | None = None
    delivery: DialogueDelivery = "spoken"
    text: str
    original_text: str
    timing_quality: str
    evidence_ids: list[str] = Field(default_factory=list)
    verification: Verification


class CurrentScriptOutput(StrictModel):
    id: str
    revision: int
    episode_id: str
    workflow_mode: str
    duration_ms: int
    media_asset_id: str
    run_id: str
    characters: list[Character]
    scenes: list[Scene]
    segments: list[CurrentSegment]
    evidence: list[Evidence]
    review_issues: list[ReviewIssue]
    verification_summary: dict
    warnings: list[str]


def current_view(script):
    data = script.model_dump(exclude={"schema_version", "version_id"})
    data["id"] = script.version_id
    data["segments"] = [s.model_dump(exclude={"human_locked", "edit_version"}) for s in script.segments]
    return CurrentScriptOutput.model_validate(data)


class ScriptDelta(StrictModel):
    kind: str = "script_delta"
    id: str
    episode_id: str
    base_revision: int
    revision: int
    changes: dict
    removed: dict[str, list[str]]


def current_delta(before, after):
    """Only transport changed public objects; evidence and original observations stay intact."""
    old, new = before.model_dump(), after.model_dump()
    changes, removed = {}, {}
    for name in ("characters", "scenes", "segments", "evidence", "review_issues"):
        previous = {item["id"]: item for item in old[name]}
        present = {item["id"]: item for item in new[name]}
        changed = [item for key, item in present.items() if previous.get(key) != item]
        if changed:
            changes[name] = changed
        deleted = [key for key in previous if key not in present]
        if deleted:
            removed[name] = deleted
    for name in ("verification_summary", "warnings"):
        if old[name] != new[name]:
            changes[name] = new[name]
    return ScriptDelta(
        id=after.id,
        episode_id=after.episode_id,
        base_revision=before.revision,
        revision=after.revision,
        changes=changes,
        removed=removed,
    )
