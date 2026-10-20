import json
import time
import tempfile
from pathlib import Path
import httpx
from pydantic import Field
from app.schemas.script import StrictModel, Interval, Evidence, Script
from app.errors import AppError
from app.providers.qwen import checked_json
from app.providers.costs import estimate_cost
from app.media.processing import cut
from app.models import tables as t
from app.workers.runtime import stage
from app.verification.engine import summarize


class VisualEvent(Interval):
    event_type: str
    visible_participants: list[str]
    observable_description: str
    unclear: bool


class Observations(StrictModel):
    events: list[VisualEvent] = Field(default_factory=list)


class SecondaryVisionProvider:
    def __init__(self, config, client=None):
        if not all(
            [
                config.secondary_vision_base_url,
                config.secondary_vision_api_key.get_secret_value(),
                config.secondary_vision_model,
            ]
        ):
            raise AppError("SECONDARY_UNCONFIGURED", "未配置独立视觉服务", 503)
        if config.secondary_vision_model == config.omni_model:
            raise AppError("SECONDARY_NOT_INDEPENDENT", "独立视觉不能重复使用主模型", 422)
        self.config = config
        self.client = client or httpx.Client(timeout=config.provider_timeout_seconds, follow_redirects=False)

    def observe(self, url):
        prompt = Path(__file__).parents[1].joinpath("prompts/secondary-1.0.txt").read_text()
        prompt += "\n" + json.dumps(Observations.model_json_schema(), ensure_ascii=False)
        raw = checked_json(
            self.client.post(
                self.config.secondary_vision_base_url.rstrip("/") + "/chat/completions",
                headers={
                    "Authorization": "Bearer " + self.config.secondary_vision_api_key.get_secret_value()
                },
                json={
                    "model": self.config.secondary_vision_model,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "video_url", "video_url": {"url": url}},
                                {"type": "text", "text": prompt},
                            ],
                        }
                    ],
                    "response_format": {"type": "json_object"},
                    "stream": False,
                },
            )
        )
        try:
            return Observations.model_validate_json(raw["choices"][0]["message"]["content"]), raw
        except (KeyError, IndexError, ValueError):
            raise AppError("MODEL_OUTPUT_INVALID", "独立视觉输出契约错误", 502) from None


def budget_allows(usages, reservation, limit):
    return (
        reservation is not None
        and reservation > 0
        and all(u.estimated_cost is not None for u in usages)
        and (sum(u.estimated_cost for u in usages) + reservation <= limit)
    )


def review_visual(lease, script, metadata, storage, config):
    targets = [i for i in script.review_issues if i.kind == "high_risk_visual" and i.status != "resolved"]
    if not targets:
        return script
    if not config.enable_secondary_vision:
        script.warnings.append("secondary_disabled: 高风险动作保留人工复核")
        return script
    try:
        provider = SecondaryVisionProvider(config)
    except AppError as error:
        script.warnings.append(error.code + ": 高风险动作保留人工复核")
        return script
    with tempfile.TemporaryDirectory(dir=config.work_dir) as directory:
        directory = Path(directory)
        source = directory / "source.mp4"
        storage.download(metadata["playback_key"], source)
        for item in targets:
            with lease.factory() as db:
                from sqlalchemy import select

                usages = db.scalars(select(t.ModelUsage).where(t.ModelUsage.run_id == lease.run_id)).all()
                run = db.get(t.AnalysisRun, lease.run_id)
                limit = min(
                    config.max_model_cost_per_episode_cny, run.config_json.get("max_model_cost_cny", 20)
                )
                if not budget_allows(usages, config.secondary_call_reservation_cny, limit):
                    script.warnings.append(
                        "BUDGET_EXCEEDED_OR_UNKNOWN: 成本/单次预留未确认，停止追加视觉请求"
                    )
                    break
                if config.max_rechecks_per_range < 1:
                    break
            start = max(0, item.start_ms - 2000)
            end = min(script.duration_ms, item.end_ms + 2000)

            def observe(_, checkpoint):
                clip = directory / "clip.mp4"
                cut(source, clip, start, end, config)
                key = f"runs/{lease.run_id}/secondary/{item.id}.mp4"
                storage.upload(clip, key, "video/mp4")
                before = time.monotonic()
                observations, raw = provider.observe(storage.sign_get(key))
                raw_key = f"runs/{lease.run_id}/secondary/{item.id}.raw.json"
                file = directory / "raw.json"
                file.write_text(json.dumps(raw, ensure_ascii=False))
                storage.upload(file, raw_key, "application/json")
                with lease.factory() as db:
                    db.add(
                        t.ModelUsage(
                            run_id=lease.run_id,
                            stage_key="secondary_review",
                            provider=config.secondary_vision_base_url.split("/")[2],
                            model=config.secondary_vision_model,
                            request_id=raw.get("id"),
                            billed_units=raw.get("usage"),
                            elapsed_ms=round((time.monotonic() - before) * 1000),
                            estimated_cost=estimate_cost(
                                config.secondary_vision_model, raw.get("usage"), config
                            ),
                            price_version=config.price_version,
                        )
                    )
                    db.commit()
                return {"events": observations.model_dump()["events"], "raw_artifact_key": raw_key}

            try:
                result = stage(
                    lease,
                    f"secondary_review:{item.id}",
                    {"range": [start, end], "model": config.secondary_vision_model, "prompt": "blind-1.0"},
                    observe,
                )
                for event in result["events"]:
                    if not 0 <= event["start_ms"] < event["end_ms"] <= end - start:
                        raise AppError("MODEL_OUTPUT_INVALID", "独立视觉时间越界", 502)
                    evidence = Evidence(
                        kind="vision",
                        model=config.secondary_vision_model,
                        text=event["observable_description"],
                        start_ms=event["start_ms"] + start,
                        end_ms=event["end_ms"] + start,
                        metadata={
                            "independent_blind_observation": True,
                            "raw_artifact_key": result["raw_artifact_key"],
                            "unclear": event["unclear"],
                            "visible_participants": event["visible_participants"],
                        },
                    )
                    script.evidence.append(evidence)
                    item.evidence_ids.append(evidence.id)
                    item.candidates.append(
                        {"source": "vision", "text": evidence.text, "evidence_id": evidence.id}
                    )
                # High-impact events remain reviewable even if model prose appears similar.
            except AppError as error:
                if error.code in ("JOB_CANCELLED", "LEASE_LOST"):
                    raise
                script.warnings.append(error.code + ": 独立视觉失败，保留人审")
    return Script.model_validate(summarize(script).model_dump())
