from datetime import datetime
from typing import Literal
from pydantic import Field, field_validator
from app.schemas.script import StrictModel, Interval, DialogueDelivery


class LoginInput(StrictModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=1024)


class ProjectInput(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    source_language: str = "zh"
    description: str = Field(default="", max_length=5000)
    genre: str = Field(default="", max_length=100)
    expected_episodes: int | None = Field(default=None, ge=1, le=10000)
    cover_asset_id: str | None = None
    default_quality: Literal["fast", "balanced", "accurate"] = "balanced"

    @field_validator("name")
    @classmethod
    def nonempty_name(cls, value):
        if not value.strip():
            raise ValueError("项目名称不能为空")
        return value.strip()


class ProjectOutput(ProjectInput):
    id: str
    created_at: datetime
    updated_at: datetime | None = None


class EpisodeInput(StrictModel):
    episode_no: int = Field(ge=1, le=1000)
    title: str = Field(default="", max_length=200)


class EpisodeOutput(EpisodeInput):
    id: str
    state: str
    duration_ms: int | None
    source_media_asset_id: str | None = None
    current_script_id: str | None = None
    review_completed_at: datetime | None = None
    updated_at: datetime | None = None


class BatchEpisodeItem(EpisodeInput):
    # Existing empty episodes may be reused only with an explicit matching identity.
    episode_id: str | None = None


class BatchEpisodesInput(StrictModel):
    items: list[BatchEpisodeItem] = Field(min_length=1, max_length=1000)


class ImportOptions(StrictModel):
    max_episodes: int
    max_file_bytes: int
    content_types: dict[str, str]


class UploadInput(StrictModel):
    episode_id: str
    filename: str = Field(min_length=1, max_length=255)
    content_type: str
    size_bytes: int = Field(gt=0)


class CompleteUpload(StrictModel):
    parts: list[dict] = Field(default_factory=list)
    etag: str | None = None


class AnalyzeInput(StrictModel):
    quality: Literal["fast", "balanced", "accurate"] = "balanced"
    mode: Literal["subtitle_timeline"] = "subtitle_timeline"
    strictness: Literal["standard", "strict"] = "standard"
    provider_config_id: Literal["default"] = "default"
    max_model_cost_cny: float = Field(default=20, gt=0)


class SceneEdit(Interval):
    heading: str = Field(min_length=1, max_length=2000)
    summary: str = Field(default="", max_length=5000)


class EditSegment(StrictModel):
    expected_revision: int = Field(ge=1)
    text: str | None = Field(default=None, min_length=1, max_length=20000)
    character_id: str | None = None
    delivery: DialogueDelivery | None = None
    start_ms: int | None = Field(default=None, ge=0)
    end_ms: int | None = Field(default=None, gt=0)
    confirm: bool = False
    scene: SceneEdit | None = None


class ResolveInput(StrictModel):
    expected_revision: int = Field(ge=1)
    action: Literal[
        "adopt_omni", "adopt_asr", "adopt_subtitle", "edit_manually", "unresolved", "confirm_no_dialogue"
    ]
    text: str | None = Field(default=None, min_length=1, max_length=20000)


class SplitSegment(StrictModel):
    expected_revision: int = Field(ge=1)
    split_at: int = Field(ge=1)
    boundary_ms: int = Field(gt=0)
    second_character_id: str | None = None
    first_delivery: DialogueDelivery | None = None
    second_delivery: DialogueDelivery | None = None
    note: str = Field(default="", max_length=1000)


class CharacterInput(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    aliases: list[str] = Field(default_factory=list)


class RangeInput(StrictModel):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    expected_revision: int = Field(ge=1)


class ExportInput(StrictModel):
    format: Literal["json", "docx", "txt", "srt"]
    filter: Literal["all", "exclude_pending", "confirmed"] = "all"


class URLInput(StrictModel):
    url: str = Field(max_length=4096)


class ImportInput(StrictModel):
    episode_id: str
    source_ref: str


class MergeSegments(StrictModel):
    expected_revision: int = Field(ge=1)
    segment_ids: list[str] = Field(min_length=2, max_length=2)


class CurrentRevision(StrictModel):
    expected_revision: int = Field(ge=1)


class CreateAction(CurrentRevision, Interval):
    scene_id: str
    character_id: str | None = None
    text: str = Field(min_length=1, max_length=20000)
