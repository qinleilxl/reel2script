from datetime import datetime, timezone
from uuid import uuid4
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    BigInteger,
    Float,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    CheckConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now():
    return datetime.now(timezone.utc)


def uid():
    return str(uuid4())


J = JSON().with_variant(JSONB, "postgresql")


class Base(DeclarativeBase):
    pass


class Entity:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class User(Entity, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Session(Entity, Base):
    __tablename__ = "sessions"
    __table_args__ = (Index("ix_session_expiry", "expires_at"),)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf_token: Mapped[str] = mapped_column(String(100))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LoginAttempt(Entity, Base):
    __tablename__ = "login_attempts"
    __table_args__ = (Index("ix_login_identity_time", "identity_hash", "created_at"),)
    identity_hash: Mapped[str] = mapped_column(String(64), index=True)


class Project(Entity, Base):
    __tablename__ = "projects"
    __table_args__ = (Index("ix_project_owner_updated", "owner_id", "deleted_at", "updated_at"),)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    source_language: Mapped[str] = mapped_column(String(20), default="zh")
    # Historical values are retained during migration, never collected or written by the product.
    authorized_use_scope: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text, default="")
    genre: Mapped[str] = mapped_column(String(100), default="")
    expected_episodes: Mapped[int | None] = mapped_column(Integer)
    cover_asset_id: Mapped[str | None] = mapped_column(String(36))
    default_quality: Mapped[str] = mapped_column(String(20), default="balanced")
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Episode(Entity, Base):
    __tablename__ = "episodes"
    __table_args__ = (UniqueConstraint("project_id", "episode_no"), CheckConstraint("episode_no >= 1"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    episode_no: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200), default="")
    source_media_asset_id: Mapped[str | None] = mapped_column(String(36))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(40), default="pending")
    current_version_id: Mapped[str | None] = mapped_column(String(36))
    current_script_id: Mapped[str | None] = mapped_column(String(36))
    review_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=now)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MediaAsset(Entity, Base):
    __tablename__ = "media_assets"
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    episode_id: Mapped[str | None] = mapped_column(ForeignKey("episodes.id"), index=True)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    r2_key: Mapped[str] = mapped_column(Text, unique=True)
    mime_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="pending")
    metadata_json: Mapped[dict] = mapped_column(J, default=dict)


class UploadSession(Entity, Base):
    __tablename__ = "upload_sessions"
    filename: Mapped[str] = mapped_column(String(255), default="")
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"))
    r2_key: Mapped[str] = mapped_column(Text, unique=True)
    expected_bytes: Mapped[int] = mapped_column(BigInteger)
    content_type: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30), default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    multipart_state: Mapped[dict] = mapped_column(J, default=dict)
    asset_id: Mapped[str | None] = mapped_column(String(36))


class URLImport(Entity, Base):
    __tablename__ = "url_import_jobs"
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"))
    source_url_masked: Mapped[str] = mapped_column(Text)
    source_host: Mapped[str] = mapped_column(String(255))
    source_ref: Mapped[str] = mapped_column(Text)  # short-lived, encrypted using server secret
    resolver: Mapped[str] = mapped_column(String(50))
    resolver_version: Mapped[str] = mapped_column(String(30), default="1.0")
    permission_attestation: Mapped[dict | None] = mapped_column(J)
    state: Mapped[str] = mapped_column(String(30), default="pending")
    reason_code: Mapped[str | None] = mapped_column(String(100))


class AnalysisRun(Entity, Base):
    __tablename__ = "analysis_runs"
    __table_args__ = (
        Index("ix_run_state_lease", "state", "lease_expires_at"),
        Index("ix_run_episode_created", "episode_id", "created_at", "id"),
    )
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30), default="analyze")
    state: Mapped[str] = mapped_column(String(40), default="queued")
    current_stage: Mapped[str | None] = mapped_column(String(50))
    config_json: Mapped[dict] = mapped_column(J, default=dict)
    lease_owner: Mapped[str | None] = mapped_column(String(100))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_json: Mapped[dict | None] = mapped_column(J)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class StageExecution(Entity, Base):
    __tablename__ = "stage_executions"
    __table_args__ = (UniqueConstraint("run_id", "stage_key", "attempt"),)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    stage_key: Mapped[str] = mapped_column(String(100))
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30), default="running")
    input_hash: Mapped[str] = mapped_column(String(64))
    artifact_key: Mapped[str | None] = mapped_column(Text)
    provider_task_id: Mapped[str | None] = mapped_column(String(100))
    result_json: Mapped[dict | None] = mapped_column(J)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Outbox(Entity, Base):
    __tablename__ = "task_outbox"
    __table_args__ = (Index("ix_outbox_pending", "status", "next_attempt_at"),)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), unique=True)
    event_type: Mapped[str] = mapped_column(String(30), default="execute")
    status: Mapped[str] = mapped_column(String(30), default="pending")
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)


class ScriptVersion(Entity, Base):
    __tablename__ = "script_versions"
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    parent_version_id: Mapped[str | None] = mapped_column(ForeignKey("script_versions.id"))
    created_by: Mapped[str] = mapped_column(String(36))
    source_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"))
    label: Mapped[str] = mapped_column(String(100))
    snapshot: Mapped[dict] = mapped_column(J)


class Character(Entity, Base):
    __tablename__ = "characters"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    display_name: Mapped[str] = mapped_column(String(200))
    aliases_json: Mapped[list] = mapped_column(J, default=list)
    description: Mapped[str] = mapped_column(Text, default="")
    source_run_id: Mapped[str | None] = mapped_column(ForeignKey("analysis_runs.id"))
    identity_status: Mapped[str] = mapped_column(String(30), default="unverified")
    source_type: Mapped[str] = mapped_column(String(20), default="model")
    role_type: Mapped[str] = mapped_column(String(30), default="unspecified")
    avatar_asset_id: Mapped[str | None] = mapped_column(String(36))
    merged_into_id: Mapped[str | None] = mapped_column(ForeignKey("characters.id"))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=now)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CurrentScript(Entity, Base):
    """One mutable draft per episode. Revisions only detect concurrent writes."""

    __tablename__ = "current_scripts"
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), unique=True, index=True)
    source_run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    dialogue_count: Mapped[int] = mapped_column(Integer, default=0)
    pending_count: Mapped[int] = mapped_column(Integer, default=0)
    confirmed_count: Mapped[int] = mapped_column(Integer, default=0)
    character_counts: Mapped[dict] = mapped_column(J, default=dict)
    snapshot: Mapped[dict] = mapped_column(J)
    updated_by: Mapped[str] = mapped_column(String(36))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ScriptScene(Entity, Base):
    __tablename__ = "script_scenes"
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"))
    index: Mapped[int] = mapped_column(Integer)
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    heading: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    version_id: Mapped[str] = mapped_column(ForeignKey("script_versions.id"))


class ScriptSegment(Entity, Base):
    __tablename__ = "script_segments"
    __table_args__ = (
        Index("ix_segments_scene_time", "scene_id", "start_ms", "end_ms"),
        CheckConstraint("start_ms >= 0 AND end_ms > start_ms"),
    )
    scene_id: Mapped[str] = mapped_column(ForeignKey("script_scenes.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"))
    type: Mapped[str] = mapped_column(String(30))
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    character_id: Mapped[str | None] = mapped_column(ForeignKey("characters.id"))
    text: Mapped[str] = mapped_column(Text)
    original_text: Mapped[str] = mapped_column(Text)
    timing_quality: Mapped[str] = mapped_column(String(30))
    verification_status: Mapped[str] = mapped_column(String(30))
    edit_version: Mapped[int] = mapped_column(Integer, default=1)
    human_locked: Mapped[bool] = mapped_column(Boolean, default=False)


class EvidenceItem(Entity, Base):
    __tablename__ = "evidence_items"
    __table_args__ = (Index("ix_evidence_run_time", "run_id", "start_ms"),)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"))
    kind: Mapped[str] = mapped_column(String(30))
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(150))
    raw_artifact_key: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(J, default=dict)


class SegmentEvidence(Base):
    __tablename__ = "segment_evidence"
    segment_id: Mapped[str] = mapped_column(ForeignKey("script_segments.id"), primary_key=True)
    evidence_id: Mapped[str] = mapped_column(ForeignKey("evidence_items.id"), primary_key=True)
    relation: Mapped[str] = mapped_column(String(30), default="support")
    alignment_score: Mapped[float | None] = mapped_column(Float)


class ASRUtterance(Entity, Base):
    __tablename__ = "asr_utterances"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    speaker_cluster_id: Mapped[str | None] = mapped_column(String(100))
    provider: Mapped[str] = mapped_column(String(100))
    raw_response_ref: Mapped[str | None] = mapped_column(Text)


class SubtitleCue(Entity, Base):
    __tablename__ = "subtitle_cues"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(30))
    confidence: Mapped[float | None] = mapped_column(Float)


class VADInterval(Entity, Base):
    __tablename__ = "vad_intervals"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(100))
    metadata_json: Mapped[dict] = mapped_column(J, default=dict)


class VerificationRun(Entity, Base):
    __tablename__ = "verification_runs"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"))
    rule_version: Mapped[str] = mapped_column(String(50))
    config_hash: Mapped[str] = mapped_column(String(64))
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    summary_json: Mapped[dict] = mapped_column(J)


class ReviewIssue(Entity, Base):
    __tablename__ = "review_issues"
    __table_args__ = (Index("ix_review_episode_state", "episode_id", "state", "severity"),)
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"))
    segment_id: Mapped[str | None] = mapped_column(ForeignKey("script_segments.id"))
    type: Mapped[str] = mapped_column(String(100))
    severity: Mapped[str] = mapped_column(String(20))
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    evidence_json: Mapped[dict] = mapped_column(J)
    state: Mapped[str] = mapped_column(String(30), default="open")
    resolution: Mapped[dict | None] = mapped_column(J)


class SegmentRevision(Entity, Base):
    __tablename__ = "segment_revisions"
    segment_id: Mapped[str] = mapped_column(ForeignKey("script_segments.id"), index=True)
    version_id: Mapped[str] = mapped_column(ForeignKey("script_versions.id"))
    author_type: Mapped[str] = mapped_column(String(20))
    author_id: Mapped[str | None] = mapped_column(String(36))
    before_json: Mapped[dict] = mapped_column(J)
    after_json: Mapped[dict] = mapped_column(J)
    rule_version: Mapped[str | None] = mapped_column(String(50))


class ModelBudgetReservation(Entity, Base):
    __tablename__ = "model_budget_reservations"
    lease_owner: Mapped[str | None] = mapped_column(String(100))
    __table_args__ = (Index("ix_budget_owner_state", "owner_id", "state"),)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    stage_key: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(20), default="held")
    reserved_cny: Mapped[float | None] = mapped_column(Numeric(18, 6))
    settled_cny: Mapped[float | None] = mapped_column(Numeric(18, 6))
    resolution_note: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ModelUsage(Entity, Base):
    __tablename__ = "model_usages"
    budget_reservation_id: Mapped[str | None] = mapped_column(ForeignKey("model_budget_reservations.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    stage_key: Mapped[str] = mapped_column(String(100))
    provider: Mapped[str] = mapped_column(String(100))
    model: Mapped[str] = mapped_column(String(150))
    request_id: Mapped[str | None] = mapped_column(String(200))
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    billed_units: Mapped[dict | None] = mapped_column(J)
    estimated_cost: Mapped[float | None] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(10), default="CNY")
    price_version: Mapped[str] = mapped_column(String(50), default="unconfigured")
    elapsed_ms: Mapped[int] = mapped_column(Integer)


class Export(Entity, Base):
    __tablename__ = "exports"
    episode_id: Mapped[str] = mapped_column(ForeignKey("episodes.id"), index=True)
    script_version_id: Mapped[str | None] = mapped_column(ForeignKey("script_versions.id"))
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id"))
    input_json: Mapped[dict | None] = mapped_column(J)
    format: Mapped[str] = mapped_column(String(10))
    r2_key: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(30), default="queued")


class Idempotency(Base):
    __tablename__ = "idempotency_keys"
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(150), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(J)
    status_code: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class GenerationPreview(Base):
    """Revisioned generation evidence, independent from the mutable current draft."""

    __tablename__ = "generation_previews"
    run_id: Mapped[str] = mapped_column(ForeignKey("analysis_runs.id"), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    payload: Mapped[dict] = mapped_column(J)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SeriesBatch(Entity, Base):
    __tablename__ = "series_batches"
    quality: Mapped[str] = mapped_column(String(20), default="balanced")
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    state: Mapped[str] = mapped_column(String(30), default="running")
    items: Mapped[list] = mapped_column(J, default=list)
    max_model_cost_cny: Mapped[float] = mapped_column(Float, default=20)
