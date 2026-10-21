import json
import time
from pathlib import Path
import tempfile
from concurrent.futures import ThreadPoolExecutor
from sqlalchemy import select
from app.config import settings
from app.media.storage import Storage
from app.media.processing import cut
from app.models import tables as t
from app.providers.qwen import QwenOmni
from app.providers.costs import estimate_cost
from app.schemas.script import Draft, Evidence, Script
from app.pipelines.media import prepare_media
from app.pipelines.normalize import chunks, merge_drafts
from app.pipelines.persistence import publish, current_script, replace_range
from app.workers.runtime import stage
from app.pipelines.subtitles import map_subtitles, MAPPING_VERSION
from app.pipelines.context import contextualize, chunk_context
from app.pipelines.preview import PreviewWriter
from app.workers.runtime import input_hash


def provider_call(lease, key, function, store, config):
    from app.providers.budget import reserve, mark_unknown

    ticket = reserve(lease, key, config)
    try:
        return _provider_call(lease, key, function, store, config, ticket)
    except Exception:
        # A timeout, raw upload failure, or crash after dispatch never releases an uncertain charge.
        mark_unknown(lease, ticket)
        raise


def _provider_call(lease, key, function, store, config, ticket):
    """Raw response and call ledger survive normalization failures and unknown billing."""
    from app.providers.budget import settle

    started = time.monotonic()
    call_id = t.uid()
    model = config.asr_model if key == "transcribing_asr" else config.omni_model
    try:
        result = function()
        raw = result.raw
    except Exception as error:
        raw = getattr(error, "raw_response", {})
        if raw:
            with tempfile.TemporaryDirectory() as directory:
                file = Path(directory) / "raw.json"
                file.write_text(json.dumps(raw, ensure_ascii=False))
                store.upload(
                    file, f"runs/{lease.run_id}/{key}/calls/{call_id}/invalid.raw.json", "application/json"
                )
        with lease.factory() as db:
            usage = raw.get("usage") or {}
            db.add(
                t.ModelUsage(
                    run_id=lease.run_id,
                    budget_reservation_id=ticket,
                    stage_key=key,
                    provider="dashscope",
                    model=model,
                    elapsed_ms=round((time.monotonic() - started) * 1000),
                    request_id=raw.get("id"),
                    input_tokens=usage.get("prompt_tokens"),
                    output_tokens=usage.get("completion_tokens"),
                    estimated_cost=estimate_cost(model, usage, config) if usage else None,
                    billed_units=usage or {"outcome": "failed_or_unknown"},
                )
            )
            settle(db, ticket, estimate_cost(model, usage, config) if usage else None)
            db.commit()
        raise
    raw_key = f"runs/{lease.run_id}/{key}/calls/{call_id}/raw.json"
    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory) / "raw.json"
        file.write_text(json.dumps(raw, ensure_ascii=False))
        store.upload(file, raw_key, "application/json")
    with lease.factory() as db:
        usage = result.usage or {}
        db.add(
            t.ModelUsage(
                run_id=lease.run_id,
                budget_reservation_id=ticket,
                stage_key=key,
                provider="dashscope",
                model=result.model,
                request_id=result.request_id,
                input_tokens=usage.get("prompt_tokens"),
                output_tokens=usage.get("completion_tokens"),
                billed_units=result.usage,
                estimated_cost=estimate_cost(result.model, result.usage, config),
                price_version=config.price_version,
                elapsed_ms=result.elapsed_ms,
            )
        )
        settle(db, ticket, estimate_cost(result.model, result.usage, config))
        db.commit()
    data = (
        result.data.model_dump() if isinstance(result.data, Draft) else [e.model_dump() for e in result.data]
    )
    return {"data": data, "raw_artifact_key": raw_key, "model": result.model, "request_id": result.request_id}


def analyze(lease):
    config = settings()
    # User-selected subtitle workflow: no independent ASR, VAD, or automatic review.
    omni = QwenOmni(config)
    metadata = prepare_media(lease)
    storage = Storage(config)
    with lease.factory() as db:
        run = db.get(t.AnalysisRun, lease.run_id)
        episode = db.get(t.Episode, run.episode_id)
        project_id = episode.project_id
        episode_id, asset_id, duration = episode.id, episode.source_media_asset_id, episode.duration_ms
        run_config = run.config_json
    context = run_config.get("project_context", {})
    preview = PreviewWriter(lease, context)
    preview.state(
        "starting", context_episode_numbers=[e["episode_no"] for e in context.get("earlier_episodes", [])]
    )
    base_start, base_end = run_config.get("start_ms", 0), run_config.get("end_ms", duration)
    ranges = (
        list(chunks(base_end - base_start, config.chunk_length_ms, config.chunk_overlap_ms))
        if base_end - base_start > config.omni_single_max_ms
        else [(0, base_end - base_start)]
    )
    parts = []
    with (
        ThreadPoolExecutor(max_workers=1) as alignment_pool,
        tempfile.TemporaryDirectory(dir=config.work_dir) as directory,
    ):
        from app.providers.ocr import subtitle_evidence

        alignment = alignment_pool.submit(
            stage,
            lease,
            "detecting_subtitles",
            {"media": asset_id, "ocr": config.ocr_provider + "-1.5"},
            lambda _, checkpoint: subtitle_evidence(storage, metadata, config, checkpoint),
        )
        directory = Path(directory)
        local_video = directory / "playback.mp4"
        if len(ranges) > 1 or run.kind == "range":
            storage.download(metadata["playback_key"], local_video)
        for index, (start, end) in enumerate(ranges):
            start, end = start + base_start, end + base_start
            key = f"analyzing_omni:{index}"
            call_context = chunk_context(context, parts)

            def generate(task_id, checkpoint, start=start, end=end, index=index, key=key):
                if run_config.get("cached_omni_only"):
                    from app.errors import AppError

                    raise AppError(
                        "CHECKPOINT_CHANGED", "视频或模型配置已变化，已停止仅复用任务，未发送新模型请求", 409
                    )
                if start == 0 and end == duration:
                    url = storage.sign_get(metadata["playback_key"])
                else:
                    clip = directory / f"chunk-{index}.mp4"
                    cut(local_video, clip, start, end, config)
                    clip_key = f"runs/{lease.run_id}/chunks/{index}.mp4"
                    storage.upload(clip, clip_key, "video/mp4")
                    url = storage.sign_get(clip_key)
                preview.state("reading_video", chunk_index=index)
                return provider_call(
                    lease,
                    key,
                    lambda: omni.generate(
                        url,
                        context=call_context,
                        reasoning_effort=run_config.get("reasoning_effort", "none"),
                        on_delta=lambda content: preview.delta(content, index, start),
                    ),
                    storage,
                    config,
                )

            result = stage(
                lease,
                key,
                {
                    "asset_id": asset_id,
                    "range": [start, end],
                    "model": config.omni_model,
                    "prompt": omni.prompt_version,
                    "reasoning_effort": run_config.get("reasoning_effort", "none"),
                    "context_hash": input_hash(call_context),
                },
                generate,
            )
            from app.pipelines.series import extend_cast

            context = extend_cast(context, result["data"]["characters"], project_id, lease.run_id)
            parts.append((contextualize(Draft.model_validate(result["data"]), context), start))
        draft = contextualize(merge_drafts(parts, base_end if run.kind == "range" else duration), context)
        preview.draft(draft)
        subtitles_result = alignment.result()
        subtitles = [Evidence.model_validate(e) for e in subtitles_result["data"]]
        if run.kind == "range":
            subtitles = [e for e in subtitles if base_start <= e.start_ms and e.end_ms <= base_end]

        def map_current():
            mapped = map_subtitles(
                draft,
                subtitles,
                base_end if run.kind == "range" else duration,
                episode_id,
                asset_id,
                lease.run_id,
            )
            mapped.duration_ms = duration
            return {"script": mapped.model_dump()}

        normalized = stage(
            lease,
            "mapping_subtitles",
            {
                "draft": draft.model_dump(),
                "subtitles": [e.model_dump() for e in subtitles],
                "mapping": MAPPING_VERSION,
                "range": [base_start, base_end],
            },
            lambda _, checkpoint: map_current(),
        )
        script = Script.model_validate(normalized["script"])
        script.warnings.extend(
            "烧录字幕按 500ms 采样识读；文字与时间可手工修订"
            if w.startswith("burned_in_ocr_uncalibrated")
            else w
            for w in subtitles_result.get("warnings", [])
        )
        for e in script.evidence:
            if e.kind == "omni":
                e.model = config.omni_model
                e.metadata["provider"] = "dashscope"
        preview.mapped(script, duration, duration, final=True)
        lease.check()
        publish_result(
            lease, run.owner_id, project_id, episode_id, script, subtitles, run.kind, base_start, base_end
        )
        preview.state("published")
        return "ready"


def publish_result(
    lease, owner_id, project_id, episode_id, script, subtitles, kind="analyze", base_start=0, base_end=None
):
    """One transactional publication boundary, shared by Worker and concurrency tests."""
    lease.check()
    with lease.factory() as db:
        # Same owner/project order as API writes; hold the run lease row until commit.
        db.scalar(select(t.User).where(t.User.id == owner_id).with_for_update(key_share=True))
        project = db.scalar(
            select(t.Project).where(t.Project.id == project_id).with_for_update(key_share=True)
        )
        episode = db.scalar(
            select(t.Episode).where(t.Episode.id == episode_id).with_for_update(key_share=True)
        )
        active_run = db.scalar(
            select(t.AnalysisRun).where(t.AnalysisRun.id == lease.run_id).with_for_update()
        )
        from app.errors import AppError

        from app.time_utils import as_utc

        if (
            not active_run
            or active_run.owner_id != owner_id
            or active_run.episode_id != episode_id
            or active_run.lease_owner != lease.owner
            or not active_run.lease_expires_at
            or as_utc(active_run.lease_expires_at) <= t.now()
            or active_run.cancel_requested_at
        ):
            raise AppError("LEASE_LOST", "任务已移交或取消，停止写入当前稿", 409)
        if (
            not project
            or project.owner_id != owner_id
            or project.deleted_at
            or not episode
            or episode.project_id != project_id
            or episode.deleted_at
        ):
            raise AppError("NOT_FOUND", "项目或剧集已删除", 404)
        if not active_run.config_json.get("publication_applied"):
            current = current_script(db, episode)
            if kind == "range" and current:
                script = replace_range(current, script, base_start, base_end)
            record = publish(db, episode, script)
            for e in subtitles:
                db.add(
                    t.SubtitleCue(
                        run_id=lease.run_id,
                        start_ms=e.start_ms,
                        end_ms=e.end_ms,
                        text=e.text,
                        kind=e.metadata.get("subtitle_kind", "unknown"),
                        confidence=e.metadata.get("confidence"),
                    )
                )
            active_run.config_json = {
                **{
                    k: v
                    for k, v in active_run.config_json.items()
                    if k not in {"candidate_only", "result_version_id"}
                },
                "publication_applied": True,
                "result_current_script_id": record.id,
                "result_revision": record.revision,
            }
        db.commit()
