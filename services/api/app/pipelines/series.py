"""Durable, bounded admission; upload and provider failures never replay a paid call implicitly."""

from copy import deepcopy
from uuid import NAMESPACE_URL, uuid5
from sqlalchemy import select, func
from app.config import settings
from app.models import tables as t
from app.workers.runtime import TERMINAL
from app.pipelines.context import project_context, GENERIC_NAMES

QUALITY_EFFORT = {"fast": "none", "balanced": "low", "accurate": "xhigh"}

ITEM_TERMINAL = {"ready", "skipped", "failed", "cancelled"}


def extend_cast(context, people, project_id, run_id):
    context = deepcopy(context)
    context.setdefault("characters", [])
    names = {name for p in context["characters"] for name in [p["name"], *p.get("aliases", [])]}
    for original in people:
        name = original.get("name", "")
        if (
            name
            and name not in names
            and name not in GENERIC_NAMES
            and "未知" not in name
            and "待确认" not in name
        ):
            person = deepcopy(original)
            # Model-local IDs (e.g. c1) are never valid shared DB identities. Both
            # early batch context and final publication derive the same scoped ID.
            person["id"] = str(uuid5(NAMESPACE_URL, f"reel2script:{project_id}:{run_id}:{name}"))
            person["description"] = person.get("description", "")[:350]
            person["aliases"] = person.get("aliases", [])[:12]
            context["characters"].append(person)
            names.add(name)
    context["characters"] = context["characters"][:50]
    return context


def batch_context(db, episode, owner):
    context = project_context(db, episode, owner)
    # Completed real model drafts can establish identities while their OCR is still running.
    # Canonical published/human names win; never read future episodes or other projects.
    stages = db.execute(
        select(t.Episode.episode_no, t.StageExecution)
        .join(t.AnalysisRun, t.AnalysisRun.episode_id == t.Episode.id)
        .join(t.StageExecution, t.StageExecution.run_id == t.AnalysisRun.id)
        .where(
            t.Episode.project_id == episode.project_id,
            t.Episode.episode_no < episode.episode_no,
            t.Episode.current_version_id.is_(None),
            t.Episode.current_script_id.is_(None),
            t.Episode.deleted_at.is_(None),
            t.AnalysisRun.owner_id == owner,
            t.AnalysisRun.kind == "analyze",
            t.AnalysisRun.state.not_in(["failed", "cancelled", "blocked"]),
            t.StageExecution.status == "completed",
            t.StageExecution.stage_key.like("analyzing_omni:%"),
        )
        .order_by(t.Episode.episode_no, t.AnalysisRun.created_at.desc(), t.StageExecution.stage_key)
    ).all()
    sources, seen = [], {}
    for number, stage in stages:
        if number in seen and seen[number] != stage.run_id:
            continue
        seen[number] = stage.run_id
        context = extend_cast(
            context,
            (stage.result_json or {}).get("data", {}).get("characters", []),
            episode.project_id,
            stage.run_id,
        )
        sources.append({"episode_no": number, "run_id": stage.run_id, "stage_id": stage.id})
    context["characters"] = context["characters"][:50]
    context["draft_cast_sources"] = sources
    return context


def advance_batches(db):
    """Called under scheduler advisory lock, in the same transaction as outbox dispatch."""
    batches = db.scalars(
        select(t.SeriesBatch)
        .where(t.SeriesBatch.state.in_(["running", "paused"]))
        .order_by(t.SeriesBatch.created_at)
    ).all()
    for batch in batches:
        # The API's write middleware takes the same owner lock before checking
        # quotas. Share that order so admission cannot race a single-episode POST.
        db.scalar(select(t.User).where(t.User.id == batch.owner_id).with_for_update(key_share=True))
        project = db.scalar(
            select(t.Project).where(t.Project.id == batch.project_id).with_for_update(key_share=True)
        )
        db.refresh(batch, with_for_update=True)
        if batch.state not in {"running", "paused"}:
            continue
        if not project or project.deleted_at:
            batch.state, batch.items = "cancelled", []
            continue
        items = deepcopy(batch.items)
        active = db.scalar(
            select(func.count())
            .select_from(t.AnalysisRun)
            .where(
                t.AnalysisRun.owner_id == batch.owner_id,
                t.AnalysisRun.kind.in_(["analyze", "range"]),
                t.AnalysisRun.state.not_in(TERMINAL),
            )
        )
        for item in items:
            if item["state"] in ITEM_TERMINAL:
                continue
            episode = db.get(t.Episode, item["episode_id"])
            if item.get("job_id"):
                job = db.get(t.AnalysisRun, item["job_id"])
                if job.state in TERMINAL:
                    item["state"] = "ready" if job.state.startswith("ready") else "failed"
                    item["error"] = job.error_json
                    item["current_script_id"] = job.config_json.get("result_current_script_id")
                else:
                    item["state"] = "generating"
                continue
            if episode.deleted_at:
                item.update(state="cancelled")
                continue
            if (episode.current_script_id or episode.current_version_id) and not item.get("replace_existing"):
                item.update(state="skipped", current_script_id=episode.current_script_id)
                continue
            asset = (
                db.get(t.MediaAsset, episode.source_media_asset_id) if episode.source_media_asset_id else None
            )
            if not asset or asset.status != "ready":
                if episode.state in {"failed", "blocked", "cancelled"}:
                    item.update(state="failed", error={"message": "视频准备失败，请在单集工作台查看原因"})
                continue
            item["state"] = "queued"
            if batch.state == "paused":
                continue
            if active >= max(1, settings().max_parallel_jobs):
                continue
            # Wait for earlier selected uploads, and bootstrap one real cast before fan-out.
            earlier = items[: items.index(item)]
            if any(p["state"] == "waiting_upload" for p in earlier):
                continue
            context = batch_context(db, episode, batch.owner_id)
            if not context["characters"] and any(p["state"] == "generating" for p in earlier):
                continue
            # A single-episode operation may already own this media; do not generate twice.
            existing = db.scalar(
                select(t.AnalysisRun).where(
                    t.AnalysisRun.episode_id == episode.id,
                    t.AnalysisRun.kind == "analyze",
                    t.AnalysisRun.state.not_in(TERMINAL),
                )
            )
            if existing:
                item.update(state="generating", job_id=existing.id)
                continue
            retry_id = item.pop("retry_job_id", None)
            run = db.get(t.AnalysisRun, retry_id) if retry_id else None
            if run:
                run.state, run.error_json, run.cancel_requested_at = "queued", None, None
                outbox = db.scalar(select(t.Outbox).where(t.Outbox.run_id == run.id))
                outbox.status, outbox.next_attempt_at = "pending", t.now()
                item.update(state="generating", job_id=run.id)
                active += 1
                continue
            run = t.AnalysisRun(
                owner_id=batch.owner_id,
                episode_id=episode.id,
                kind="analyze",
                config_json={
                    "mode": "subtitle_timeline",
                    "quality": batch.quality,
                    "reasoning_effort": QUALITY_EFFORT[batch.quality],
                    "replace_current": True,
                    "project_context": context,
                    "series_batch_id": batch.id,
                    "max_model_cost_cny": batch.max_model_cost_cny,
                },
            )
            db.add(run)
            db.flush()
            db.add(t.Outbox(run_id=run.id))
            item.update(state="generating", job_id=run.id)
            active += 1
        batch.items = items
        if all(i["state"] in ITEM_TERMINAL for i in items):
            batch.state = (
                "completed_with_errors" if any(i["state"] == "failed" for i in items) else "completed"
            )
