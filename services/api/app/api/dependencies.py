from fastapi import Request
from sqlalchemy import select
from app.errors import AppError
from app.models.tables import Project, Episode


def db_for(request: Request):
    return request.state.db


def user_for(request: Request):
    if not getattr(request.state, "user", None):
        raise AppError("UNAUTHENTICATED", "请先登录", 401)
    return request.state.user


def project_for(db, owner_id, project_id, lock=False):
    query = select(Project).where(
        Project.id == project_id, Project.owner_id == owner_id, Project.deleted_at.is_(None)
    )
    project = db.scalar(query.with_for_update(key_share=True) if lock else query)
    if not project:
        raise AppError("NOT_FOUND", "项目不存在或无访问权限", 404)
    return project


def episode_for(db, owner_id, episode_id, lock=False):
    query = (
        select(Episode)
        .join(Project)
        .where(
            Episode.id == episode_id,
            Episode.deleted_at.is_(None),
            Project.owner_id == owner_id,
            Project.deleted_at.is_(None),
        )
    )
    episode = db.scalar(query.with_for_update(key_share=True) if lock else query)
    if not episode:
        raise AppError("NOT_FOUND", "剧集不存在或无访问权限", 404)
    return episode
