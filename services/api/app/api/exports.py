"""Current-draft export: selected episodes, deterministic preview and frozen job input."""

from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import select
from app.api.dependencies import db_for, user_for, episode_for, project_for
from app.api.analysis import create_job
from app.config import settings
from app.errors import AppError
from app.media.storage import Storage
from app.models import tables as t
from app.schemas.api import ExportInput
from app.pipelines.persistence import current_script
from app.exporters.screenplay import format_screenplay
from app.exporters.documents import preview_book, exportable_count

router = APIRouter(prefix="/api/v1")


class ProjectExportInput(ExportInput):
    episode_ids: list[str] = Field(min_length=1, max_length=1000)
    preview_token: str | None = None


def filter_script(script, mode):
    script = script.model_copy(deep=True)
    original = len(script.segments)
    unknown = {c.id for c in script.characters if "未知" in c.name or "待确认" in c.name}
    pending = {sid for i in script.review_issues if i.status != "resolved" for sid in i.segment_ids}
    if mode != "all":

        def include(segment):
            confirmed = segment.verification.status == "human_verified"
            if mode == "confirmed":
                return confirmed
            uncertain = (
                segment.verification.requires_human_review
                or segment.id in pending
                or (
                    segment.type == "dialogue"
                    and (not segment.character_id or segment.character_id in unknown or segment.delivery == "unknown")
                )
            )
            return confirmed or not uncertain

        script.segments = [s for s in script.segments if include(s)]
        ids = {s.id for s in script.segments}
        script.review_issues = [i for i in script.review_issues if set(i.segment_ids) <= ids]
        used_scenes = {s.scene_id for s in script.segments}
        script.scenes = [s for s in script.scenes if s.id in used_scenes]
    return script, original - len(script.segments)


def prepare(db, owner, project_id, ids, mode):
    if len(set(ids)) != len(ids):
        raise AppError("INVALID_EXPORT", "选集不能重复", 422)
    project = project_for(db, owner, project_id)
    episodes = db.scalars(
        select(t.Episode)
        .where(
            t.Episode.project_id == project_id,
            t.Episode.id.in_(ids),
            t.Episode.deleted_at.is_(None),
        )
        .order_by(t.Episode.episode_no)
    ).all()
    if len(episodes) != len(ids):
        raise AppError("NOT_FOUND", "选择中包含不存在或无权限的剧集", 404)
    missing, entries, omitted = [], [], 0
    for episode in episodes:
        script = current_script(db, episode)
        if not script:
            missing.append(
                {"episode_id": episode.id, "episode_no": episode.episode_no, "title": episode.title}
            )
            continue
        script, removed = filter_script(script, mode)
        omitted += removed
        entries.append(
            {
                "episode_id": episode.id,
                "episode_no": episode.episode_no,
                "title": episode.title,
                "script": script.model_dump(),
                "omitted_count": removed,
            }
        )
    from app.workers.runtime import input_hash

    return (
        project,
        episodes,
        entries,
        {
            "missing": missing,
            "selected_count": len(ids),
            "available_count": len(entries),
            "omitted_count": omitted,
            "input_token": input_hash({"title": project.name, "episodes": entries, "filter": mode}),
            "included_count": sum(len(e["script"]["segments"]) for e in entries),
            "filter": mode,
        },
    )


@router.post("/projects/{project_id}/exports/preview")
def preview_export(project_id: str, body: ProjectExportInput, request: Request):
    db, user = db_for(request), user_for(request)
    project, _, entries, info = prepare(db, user.id, project_id, body.episode_ids, body.filter)
    from app.schemas.script import Script

    return {
        **info,
        "format": body.format,
        "exportable_count": exportable_count(
            [(e["episode_no"], Script.model_validate(e["script"])) for e in entries], body.format
        ),
        "preview_text": preview_book(
            [(e["episode_no"], Script.model_validate(e["script"])) for e in entries],
            body.format,
            project.name,
        )
        if entries
        else "",
        "episodes": [
            {
                "episode_id": e["episode_id"],
                "episode_no": e["episode_no"],
                "title": e["title"],
                "screenplay": format_screenplay(
                    Script.model_validate(e["script"]), e["episode_no"]
                ).model_dump(),
            }
            for e in entries
        ],
    }


def enqueue(db, user, project_id, ids, format, mode, preview_token=None):
    project_for(db, user.id, project_id, True)
    project, episodes, entries, info = prepare(db, user.id, project_id, ids, mode)
    if preview_token is not None and preview_token != info["input_token"]:
        raise AppError("EDIT_CONFLICT", "当前稿已变化，请刷新内容预览后重新导出", 409)
    if info["missing"]:
        numbers = "、".join(str(e["episode_no"]) for e in info["missing"])
        raise AppError("SCRIPT_NOT_READY", f"第 {numbers} 集尚无当前稿，请在范围中排除后再导出", 409)
    from app.schemas.script import Script

    if not exportable_count([(e["episode_no"], Script.model_validate(e["script"])) for e in entries], format):
        raise AppError("EMPTY_EXPORT", "此筛选范围没有可导出的条目", 409)
    record = t.Export(
        episode_id=episodes[0].id,
        project_id=project_id,
        format=format,
        input_json={"title": project.name, "episodes": entries, "filter": mode},
    )
    db.add(record)
    project.updated_at = t.now()
    db.flush()
    job = create_job(db, user.id, episodes[0], "export", {"export_id": record.id})
    return {**job, "export_id": record.id, **info}


@router.post("/projects/{project_id}/exports")
def create_project_export(project_id: str, body: ProjectExportInput, request: Request):
    db, user = db_for(request), user_for(request)
    return enqueue(db, user, project_id, body.episode_ids, body.format, body.filter, body.preview_token)


@router.post("/episodes/{episode_id}/exports")
def create_export(episode_id: str, body: ExportInput, request: Request):
    db, user = db_for(request), user_for(request)
    episode = episode_for(db, user.id, episode_id, True)
    return enqueue(db, user, episode.project_id, [episode.id], body.format, body.filter)


@router.get("/exports/{export_id}")
def export_status(export_id: str, request: Request):
    db = db_for(request)
    row = db.get(t.Export, export_id)
    if not row:
        raise AppError("NOT_FOUND", "导出不存在", 404)
    episode_for(db, user_for(request).id, row.episode_id)
    return {
        "id": row.id,
        "state": row.state,
        "format": row.format,
        "expires_in": settings().r2_signed_get_ttl_seconds,
        "url": Storage(settings()).sign_get(row.r2_key) if row.state == "ready" else None,
    }
