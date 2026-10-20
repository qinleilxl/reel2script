"""Owned project roles and atomic current-draft references, without extra recognition models."""

from typing import Literal
from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import select
from app.api.dependencies import db_for, user_for, project_for
from app.errors import AppError
from app.models import tables as t
from app.pipelines.persistence import current_script, counts_for, write_current
from app.schemas.script import StrictModel
from app.workers.runtime import input_hash

router = APIRouter(prefix="/api/v1")


class RoleInput(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    aliases: list[str] = Field(default_factory=list, max_length=30)
    description: str = Field(default="", max_length=5000)
    role_type: Literal["unspecified", "lead", "supporting", "extra", "narrator"] = "unspecified"
    status: Literal["candidate", "confirmed"] = "confirmed"
    avatar_asset_id: str | None = None


class RoleEdit(RoleInput):
    expected_revision: int = Field(ge=1)


class MergeSelection(StrictModel):
    target_id: str
    source_ids: list[str] = Field(min_length=1, max_length=50)


class MergeConfirmation(MergeSelection):
    preview_token: str


def roles_for(db, project_id):
    return db.scalars(
        select(t.Character)
        .where(
            t.Character.project_id == project_id,
            t.Character.merged_into_id.is_(None),
            t.Character.deleted_at.is_(None),
        )
        .order_by(t.Character.created_at)
    ).all()


def role_for(db, project_id, role_id):
    row = db.get(t.Character, role_id)
    if not row or row.project_id != project_id or row.merged_into_id or row.deleted_at:
        raise AppError("NOT_FOUND", "角色不存在或已合并", 404)
    return row


def references(db, project_id):
    return db.execute(
        select(
            t.Episode.id,
            t.Episode.episode_no,
            t.Episode.title,
            t.CurrentScript.revision,
            t.CurrentScript.character_counts,
        )
        .join(t.CurrentScript, t.CurrentScript.episode_id == t.Episode.id)
        .where(
            t.Episode.project_id == project_id,
            t.Episode.deleted_at.is_(None),
        )
        .order_by(t.Episode.episode_no)
    ).all()


def role_output(row, refs):
    used = [
        {
            "episode_id": e.id,
            "episode_no": e.episode_no,
            "title": e.title,
            "dialogue_count": e.character_counts.get(row.id, 0),
        }
        for e in refs
        if row.id in e.character_counts
    ]
    return {
        "id": row.id,
        "name": row.display_name,
        "aliases": row.aliases_json,
        "description": row.description,
        "role_type": row.role_type,
        "status": "confirmed" if row.identity_status in {"human_corrected", "confirmed"} else "candidate",
        "source_type": row.source_type,
        "avatar_asset_id": row.avatar_asset_id,
        "revision": row.revision,
        "updated_at": row.updated_at,
        "episodes": used,
        "episode_count": len(used),
        "dialogue_count": sum(e["dialogue_count"] for e in used),
    }


def validate_avatar(db, user_id, project_id, asset_id):
    from app.api.images import attach_image

    attach_image(db, user_id, project_id, asset_id)


def apply_role(row, body):
    row.display_name = body.name.strip()
    if not row.display_name:
        raise AppError("INVALID_CHARACTER", "角色名称不能为空", 422)
    row.aliases_json = list(dict.fromkeys(a.strip() for a in body.aliases if a.strip()))
    if any(len(a) > 200 for a in row.aliases_json):
        raise AppError("INVALID_CHARACTER", "别名不能超过 200 个字符", 422)
    row.description, row.role_type = body.description, body.role_type
    row.identity_status = "confirmed" if body.status == "confirmed" else "unverified"
    row.avatar_asset_id, row.updated_at = body.avatar_asset_id, t.now()


@router.get("/projects/{project_id}/characters")
def list_roles(project_id: str, request: Request):
    db, user = db_for(request), user_for(request)
    project_for(db, user.id, project_id)
    refs = references(db, project_id)
    rows = [role_output(row, refs) for row in roles_for(db, project_id)]
    return {
        "items": rows,
        "stats": {
            "total": len(rows),
            "confirmed": sum(r["status"] == "confirmed" for r in rows),
            "candidate": sum(r["status"] == "candidate" for r in rows),
            "referenced": sum(r["dialogue_count"] > 0 for r in rows),
        },
    }


@router.post("/projects/{project_id}/characters", status_code=201)
def create_role(project_id: str, body: RoleInput, request: Request):
    db, user = db_for(request), user_for(request)
    project = project_for(db, user.id, project_id, True)
    validate_avatar(db, user.id, project_id, body.avatar_asset_id)
    row = t.Character(project_id=project_id, display_name=body.name, source_type="manual")
    apply_role(row, body)
    db.add(row)
    project.updated_at = t.now()
    db.flush()
    return role_output(row, [])


@router.patch("/projects/{project_id}/characters/{role_id}")
def edit_role(project_id: str, role_id: str, body: RoleEdit, request: Request):
    db, user = db_for(request), user_for(request)
    project = project_for(db, user.id, project_id, True)
    row = role_for(db, project_id, role_id)
    if row.revision != body.expected_revision:
        raise AppError("EDIT_CONFLICT", "角色已被其他窗口修改，请刷新后重试", 409)
    validate_avatar(db, user.id, project_id, body.avatar_asset_id)
    apply_role(row, body)
    row.revision += 1
    project.updated_at = t.now()
    refs = references(db, project_id)
    for ref in refs:
        if row.id not in ref.character_counts:
            continue
        episode = db.get(t.Episode, ref.id)
        current = db.get(t.CurrentScript, episode.current_script_id)
        projected = current_script(db, episode)
        current.pending_count = counts_for(projected)["pending_count"]
        current.revision += 1
        current.updated_at, current.updated_by = t.now(), user.id
        episode.review_completed_at, episode.updated_at = None, t.now()
    return role_output(row, refs)


@router.delete("/projects/{project_id}/characters/{role_id}")
def delete_role(project_id: str, role_id: str, request: Request):
    db, user = db_for(request), user_for(request)
    project = project_for(db, user.id, project_id, True)
    row = role_for(db, project_id, role_id)
    if any(row.id in r.character_counts for r in references(db, project_id)):
        raise AppError("CHARACTER_IN_USE", "该角色仍被当前稿引用，请先合并或修改相关条目", 409)
    row.deleted_at, project.updated_at = t.now(), t.now()
    return {"deleted": True}


def merge_preview(db, project_id, body):
    target = role_for(db, project_id, body.target_id)
    if len(set(body.source_ids)) != len(body.source_ids) or body.target_id in body.source_ids:
        raise AppError("INVALID_MERGE", "请选择不同的保留角色和来源角色", 422)
    sources = [role_for(db, project_id, role_id) for role_id in body.source_ids]
    refs = references(db, project_id)
    affected = [
        {
            "episode_id": r.id,
            "episode_no": r.episode_no,
            "title": r.title,
            "revision": r.revision,
            "dialogue_count": sum(r.character_counts.get(s.id, 0) for s in sources),
        }
        for r in refs
        if any(s.id in r.character_counts for s in sources)
    ]
    token = input_hash(
        {
            "target": [target.id, target.revision],
            "sources": sorted((s.id, s.revision) for s in sources),
            "affected": affected,
        }
    )
    return (
        target,
        sources,
        {
            "preview_token": token,
            "episodes": affected,
            "dialogue_count": sum(r["dialogue_count"] for r in affected),
        },
    )


@router.post("/projects/{project_id}/character-merges/preview")
def preview_merge(project_id: str, body: MergeSelection, request: Request):
    db, user = db_for(request), user_for(request)
    project_for(db, user.id, project_id, True)
    return merge_preview(db, project_id, body)[2]


@router.post("/projects/{project_id}/character-merges")
def merge_roles(project_id: str, body: MergeConfirmation, request: Request):
    db, user = db_for(request), user_for(request)
    project = project_for(db, user.id, project_id, True)
    target, sources, impact = merge_preview(db, project_id, body)
    if impact["preview_token"] != body.preview_token:
        raise AppError("EDIT_CONFLICT", "角色引用已变化，请重新查看合并影响", 409)
    for source in sources:
        source.merged_into_id, source.updated_at = target.id, t.now()
        source.revision += 1
    db.flush()
    for ref in impact["episodes"]:
        episode = db.get(t.Episode, ref["episode_id"])
        script = current_script(db, episode)
        write_current(db, episode, script, user.id)
    project.updated_at = t.now()
    return {"target_id": target.id, "merged_ids": body.source_ids, "impact": impact}
