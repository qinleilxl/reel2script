from typing import Literal
from uuid import uuid4
import re
from pydantic import BaseModel, ConfigDict, Field, model_validator

DialogueDelivery = Literal["spoken", "inner_monologue", "voice_over", "unknown"]


def uid() -> str:
    return str(uuid4())


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_serialization_defaults_required=True)


class Interval(StrictModel):
    start_ms: int = Field(ge=0, strict=True)
    end_ms: int = Field(gt=0, strict=True)

    @model_validator(mode="after")
    def ordered(self):
        if self.start_ms >= self.end_ms:
            raise ValueError("区间必须满足 start_ms < end_ms")
        return self


class Character(StrictModel):
    id: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    description: str = ""


class Scene(Interval):
    id: str
    index: int = Field(ge=1)
    heading: str
    summary: str = ""


class DraftSegment(Interval):
    id: str
    scene_id: str
    type: Literal["dialogue", "action", "narration", "onscreen_text", "inference_note"]
    character_id: str | None = None
    delivery: DialogueDelivery = "spoken"
    text: str = Field(min_length=1)
    evidence_modalities: list[Literal["audio", "visual"]] = Field(default_factory=list)
    # Model observations only; retained in evidence, never treated as calibrated verification.
    speaker_evidence: list[Literal["voice_match", "lip_sync", "turn_change", "offscreen_context"]] = Field(
        default_factory=list
    )
    speaker_uncertain: bool = False
    delivery_evidence: list[Literal["explicit_caption", "lip_sync", "audio_treatment", "scene_context"]] = Field(
        default_factory=list
    )
    timing_quality: Literal["estimated"] = "estimated"
    verification_status: Literal["unverified"] = "unverified"
    uncertainty_notes: list[str] = Field(default_factory=list)


class Draft(StrictModel):
    characters: list[Character]
    scenes: list[Scene]
    segments: list[DraftSegment]

    @model_validator(mode="after")
    def references(self):
        for group in [self.characters, self.scenes, self.segments]:
            if len({s.id for s in group}) != len(group):
                raise ValueError("重复 ID")
        scenes = {s.id: s for s in self.scenes}
        characters = {c.id for c in self.characters}
        for s in self.segments:
            if s.type != "dialogue" and s.delivery != "spoken":
                raise ValueError("发声方式仅用于对白；旁白使用 narration")
            if s.scene_id not in scenes:
                raise ValueError("场次引用不存在")
            if s.character_id is not None and s.character_id not in characters:
                raise ValueError("角色引用不存在")
            scene = scenes[s.scene_id]
            if not scene.start_ms <= s.start_ms < s.end_ms <= scene.end_ms:
                raise ValueError("场次必须覆盖片段范围")
        return self


class Evidence(Interval):
    id: str = Field(default_factory=uid)
    kind: Literal["omni", "asr", "vad", "subtitle", "vision", "user", "media_metadata"]
    text: str = ""
    model: str = ""
    metadata: dict = Field(default_factory=dict)


class Verification(StrictModel):
    status: Literal["auto_verified", "auto_corrected", "needs_review", "human_verified", "unverified"] = (
        "unverified"
    )
    reasons: list[str] = Field(default_factory=list)
    automatic_resolution: dict | None = None
    requires_human_review: bool = False
    last_verified_run_id: str | None = None


class Segment(Interval):
    id: str
    scene_id: str
    type: Literal["dialogue", "action", "narration", "onscreen_text", "inference_note"]
    character_id: str | None = None
    delivery: DialogueDelivery = "spoken"
    text: str
    original_text: str
    timing_quality: Literal["estimated", "aligned", "manual"] = "estimated"
    evidence_ids: list[str] = Field(default_factory=list)
    verification: Verification = Field(default_factory=Verification)
    edit_version: int = 1
    human_locked: bool = False

    @model_validator(mode="before")
    @classmethod
    def legacy_explicit_delivery(cls, value):
        # Only migrate an explicit old os/vo label, never infer thoughts from prose.
        if isinstance(value, dict) and "delivery" not in value and value.get("type") == "dialogue":
            label = re.match(r"^[^：:\n]+?(os|vo)[：:]", value.get("text", ""), re.I)
            if label:
                return {**value, "delivery": "inner_monologue" if label[1].lower() == "os" else "voice_over"}
        return value


class ReviewIssue(Interval):
    id: str = Field(default_factory=uid)
    kind: str
    severity: Literal["low", "medium", "high"] = "medium"
    status: Literal["open", "resolved", "unresolved"] = "open"
    segment_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    candidates: list[dict] = Field(default_factory=list)
    resolution: dict | None = None


class Script(StrictModel):
    schema_version: Literal["2.1"] = "2.1"
    workflow_mode: Literal["legacy_auto_verify", "subtitle_timeline"] = "legacy_auto_verify"
    episode_id: str
    duration_ms: int = Field(gt=0)
    media_asset_id: str
    run_id: str
    version_id: str = Field(default_factory=uid)
    revision: int = Field(default=1, ge=1)
    characters: list[Character]
    scenes: list[Scene]
    segments: list[Segment]
    evidence: list[Evidence] = Field(default_factory=list)
    review_issues: list[ReviewIssue] = Field(default_factory=list)
    verification_summary: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def integrity(self):
        scenes = {s.id: s for s in self.scenes}
        evidence = {e.id for e in self.evidence}
        characters = {c.id for c in self.characters}
        for group in [self.scenes, self.segments, self.evidence, self.characters, self.review_issues]:
            if len({x.id for x in group}) != len(group):
                raise ValueError("重复实体 ID")
        for interval in [*self.scenes, *self.segments, *self.evidence, *self.review_issues]:
            if interval.end_ms > self.duration_ms:
                raise ValueError("时间超出 ffprobe 时长")
        for segment in self.segments:
            if segment.type != "dialogue" and segment.delivery != "spoken":
                raise ValueError("发声方式仅用于对白；旁白使用 narration")
            scene = scenes.get(segment.scene_id)
            if scene is None or not scene.start_ms <= segment.start_ms < segment.end_ms <= scene.end_ms:
                raise ValueError("片段场次引用或覆盖错误")
            if segment.character_id is not None and segment.character_id not in characters:
                raise ValueError("未知角色引用")
            if not set(segment.evidence_ids) <= evidence:
                raise ValueError("未知证据引用")
        ids = {s.id for s in self.segments}
        for issue in self.review_issues:
            if not set(issue.segment_ids) <= ids or not set(issue.evidence_ids) <= evidence:
                raise ValueError("未知问题关联")
        return self
