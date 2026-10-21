from functools import lru_cache
from typing import Literal
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file="infra/.env", extra="ignore", env_ignore_empty=True)
    app_env: str = "development"
    public_web_origin: str = "http://localhost:5173"
    api_public_origin: str = "http://localhost:8000"
    database_url: str = "postgresql+psycopg://app:CHANGE_ME@localhost:5432/reel2script"
    redis_url: str = "redis://localhost:6379/0"
    session_secret: SecretStr = SecretStr("")
    session_ttl_seconds: int = 43200
    edit_replay_retention_days: int = Field(default=7, ge=1)
    maintenance_batch_size: int = Field(default=500, ge=1, le=5000)
    model_budget_mode: Literal["observe", "enforce"] = "observe"
    omni_call_reservation_cny: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    owner_model_budget_cny: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    project_model_budget_cny: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    r2_endpoint: str = ""
    r2_bucket: str = ""
    r2_access_key_id: SecretStr = SecretStr("")
    r2_secret_access_key: SecretStr = SecretStr("")
    r2_signed_get_ttl_seconds: int = 3600
    dashscope_api_key: SecretStr = SecretStr("")
    dashscope_base_url: str = ""
    dashscope_asr_base_url: str = ""
    omni_model: str = "qwen3.8-omni-flash"
    omni_reasoning_effort: Literal["none", "low", "medium", "xhigh"] = "low"
    asr_model: str = "qwen3-asr-flash-filetrans"
    asr_enable_words: bool = True
    asr_language: str = ""
    asr_diarization_enabled: bool = False
    secondary_vision_model: str = ""
    secondary_vision_base_url: str = ""
    secondary_vision_api_key: SecretStr = SecretStr("")
    provider_timeout_seconds: int = 240
    asr_poll_timeout_seconds: int = 1800
    max_video_duration_ms: int = 600000
    max_file_bytes: int = 524288000
    max_parallel_jobs: int = Field(default=3, ge=1, le=16)
    worker_concurrency: int = Field(default=3, ge=1, le=16)
    max_episodes: int = Field(default=200, ge=1, le=1000)
    max_rechecks_per_range: int = 1
    max_model_cost_per_episode_cny: float = 20
    # Unknown prices never silently mean zero. Supplemental requests require a configured reservation.
    secondary_call_reservation_cny: float | None = None
    price_version: str = "unconfigured"
    model_unit_prices: dict[str, dict[str, float]] = {}
    enable_ocr_when_subtitles_detected: bool = True
    ocr_provider: str = "rapidocr"
    enable_secondary_vision: bool = True
    mock_providers: bool = False
    direct_media_hosts: str = ""
    metadata_hosts: str = "hongguoduanju.com,www.hongguoduanju.com"
    asr_result_hosts: str = "dashscope-result-bj.oss-cn-beijing.aliyuncs.com"
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    work_dir: str = "var/work"
    chunk_length_ms: int = 90000
    chunk_overlap_ms: int = 3000
    omni_single_max_ms: int = 180000
    lease_seconds: int = 120

    @model_validator(mode="after")
    def safe_mode(self):
        # Accept the full official submit URL as well as the documented /api/v1 base.
        suffix = "/services/audio/asr/transcription"
        self.dashscope_asr_base_url = self.dashscope_asr_base_url.rstrip("/")
        if self.dashscope_asr_base_url.endswith(suffix):
            self.dashscope_asr_base_url = self.dashscope_asr_base_url[: -len(suffix)]
        if self.mock_providers:
            raise ValueError("本应用不装配 Mock Provider；fixture 仅可由测试显式加载")
        if self.app_env == "production":
            if len(self.session_secret.get_secret_value()) < 32 or any(
                marker in self.session_secret.get_secret_value() for marker in ["CHANGE_ME", "YOUR_"]
            ):
                raise ValueError("生产 SESSION_SECRET 必须至少 32 字符")
            if not self.public_web_origin.startswith("https://"):
                raise ValueError("生产 Web 必须使用 HTTPS")
            if not self.database_url.startswith("postgresql"):
                raise ValueError("生产必须使用 PostgreSQL")
        return self


@lru_cache
def settings() -> Settings:
    return Settings()
