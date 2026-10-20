from fastapi import APIRouter, Request, Response
from sqlalchemy import select, func, text
from redis import Redis
from app.config import settings
from app.auth.service import login
from app.api.dependencies import db_for, user_for, project_for, episode_for
from app.models.tables import Project, Episode, now
from app.schemas.api import (
    LoginInput,
    ProjectInput,
    ProjectOutput,
    EpisodeInput,
    EpisodeOutput,
    BatchEpisodesInput,
    ImportOptions,
)
from app.errors import AppError
from app.schemas.script import StrictModel
from pydantic import Field

router = APIRouter(prefix="/api/v1")


class EpisodeTitle(StrictModel):
    title: str = Field(max_length=200)
    expected_title: str


@router.patch("/episodes/{episode_id}")
def rename_episode(episode_id: str, body: EpisodeTitle, request: Request):
    db, user = db_for(request), user_for(request)
    episode = episode_for(db, user.id, episode_id, True)
    if episode.title != body.expected_title:
        raise AppError("EDIT_CONFLICT", "标题已被其他窗口修改，请刷新后重试", 409)
    episode.title, episode.updated_at = body.title.strip(), now()
    db.get(Project, episode.project_id).updated_at = now()
    return {"id": episode.id, "title": episode.title}


@router.delete("/episodes/{episode_id}")
def delete_episode(episode_id: str, request: Request):
    from app.models.tables import AnalysisRun, Outbox, Export
    from app.workers.runtime import TERMINAL

    db, user = db_for(request), user_for(request)
    episode = episode_for(db, user.id, episode_id, True)
    project = project_for(db, user.id, episode.project_id, True)
    episode.deleted_at, episode.updated_at = now(), now()
    # Reserve its former number for future uploads while task tombstones keep stable IDs.
    largest = db.scalar(select(func.max(Episode.episode_no)).where(Episode.project_id == project.id)) or 0
    episode.episode_no = max(10000, largest) + 1
    for run in db.scalars(select(AnalysisRun).where(AnalysisRun.episode_id == episode.id)):
        if run.state not in TERMINAL or run.lease_owner:
            run.cancel_requested_at = now()
            if not run.lease_owner:
                run.state = "cancelled"
    project_episodes = select(Episode.id).where(Episode.project_id == project.id)
    affected_exports = {
        row.id
        for row in db.scalars(select(Export).where(Export.episode_id.in_(project_episodes)))
        if row.episode_id == episode.id
        or any(entry["episode_id"] == episode.id for entry in (row.input_json or {}).get("episodes", []))
    }
    for run in db.scalars(
        select(AnalysisRun).where(AnalysisRun.episode_id.in_(project_episodes), AnalysisRun.kind == "export")
    ):
        if run.config_json.get("export_id") in affected_exports or any(
            item.get("episode_id") == episode.id for item in run.config_json.get("book_versions", [])
        ):
            run.cancel_requested_at = now()
            if not run.lease_owner and run.state not in TERMINAL:
                run.state = "cancelled"
    cleanup = AnalysisRun(
        owner_id=user.id,
        episode_id=episode.id,
        kind="cleanup",
        config_json={"project_id": project.id, "episode_id": episode.id},
    )
    db.add(cleanup)
    db.flush()
    db.add(Outbox(run_id=cleanup.id))
    project.updated_at = now()
    return {"state": "deletion_requested", "job_id": cleanup.id}


@router.post("/auth/login")
def login_route(body: LoginInput, request: Request, response: Response):
    config = settings()
    token, csrf, user = login(
        db_for(request), body.email, body.password, request.client.host if request.client else "local", config
    )
    response.set_cookie(
        "r2s_session",
        token,
        httponly=True,
        secure=config.app_env == "production",
        samesite="strict",
        max_age=config.session_ttl_seconds,
        path="/",
    )
    return {"id": user.id, "email": user.email, "csrf_token": csrf}


@router.get("/auth/me")
def me(request: Request):
    user = user_for(request)
    return {"id": user.id, "email": user.email, "csrf_token": request.state.session.csrf_token}


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    user_for(request)
    db_for(request).delete(request.state.session)
    response.delete_cookie("r2s_session", path="/")
    return {"logged_out": True}


@router.get("/projects", response_model=list[ProjectOutput])
def projects(request: Request):
    return (
        db_for(request)
        .scalars(
            select(Project)
            .where(Project.owner_id == user_for(request).id, Project.deleted_at.is_(None))
            .order_by(Project.created_at.desc())
        )
        .all()
    )


@router.post("/projects", response_model=ProjectOutput, status_code=201)
def create_project(body: ProjectInput, request: Request):
    project = Project(owner_id=user_for(request).id, **body.model_dump())
    db_for(request).add(project)
    db_for(request).flush()
    from app.api.images import attach_image

    attach_image(db_for(request), user_for(request).id, project.id, body.cover_asset_id)
    return project


@router.get("/projects/{project_id}", response_model=ProjectOutput)
def get_project(project_id: str, request: Request):
    return project_for(db_for(request), user_for(request).id, project_id)


@router.patch("/projects/{project_id}", response_model=ProjectOutput)
def edit_project(project_id: str, body: ProjectInput, request: Request):
    project = project_for(db_for(request), user_for(request).id, project_id, True)
    from app.api.images import attach_image

    attach_image(db_for(request), user_for(request).id, project.id, body.cover_asset_id)
    for key, value in body.model_dump().items():
        setattr(project, key, value)
    project.updated_at = now()
    return project


@router.delete("/projects/{project_id}")
def delete_project(project_id: str, request: Request):
    db = db_for(request)
    project = project_for(db, user_for(request).id, project_id, True)
    project.deleted_at = now()
    from app.models.tables import AnalysisRun, Outbox

    for active in db.scalars(
        select(AnalysisRun)
        .join(Episode)
        .where(
            Episode.project_id == project.id,
            AnalysisRun.kind != "cleanup",
            AnalysisRun.state.not_in(
                ["ready", "ready_auto", "ready_with_issues", "failed", "cancelled", "blocked"]
            ),
        )
    ):
        active.cancel_requested_at = now()
        if not active.lease_owner:
            active.state = "cancelled"

    cleanup_episode_id = db.scalar(select(Episode.id).where(Episode.project_id == project.id))
    if cleanup_episode_id is None:
        anchor = Episode(
            project_id=project.id, episode_no=1, title="已删除剧集", state="deleted", deleted_at=now()
        )
        db.add(anchor)
        db.flush()
        cleanup_episode_id = anchor.id
    run = AnalysisRun(
        owner_id=project.owner_id,
        episode_id=cleanup_episode_id,
        kind="cleanup",
        config_json={"project_id": project.id},
    )
    db.add(run)
    db.flush()
    db.add(Outbox(run_id=run.id))
    return {"state": "deletion_requested", "retention_notice": "备份按部署保留期到期删除"}


@router.get("/projects/{project_id}/episodes", response_model=list[EpisodeOutput])
def episodes(project_id: str, request: Request):
    project_for(db_for(request), user_for(request).id, project_id)
    return (
        db_for(request)
        .scalars(
            select(Episode)
            .where(Episode.project_id == project_id, Episode.deleted_at.is_(None))
            .order_by(Episode.episode_no)
        )
        .all()
    )


@router.post("/projects/{project_id}/episodes", response_model=EpisodeOutput, status_code=201)
def create_episode(project_id: str, body: EpisodeInput, request: Request):
    db = db_for(request)
    project = project_for(db, user_for(request).id, project_id, True)
    if (
        db.scalar(
            select(func.count())
            .select_from(Episode)
            .where(Episode.project_id == project_id, Episode.deleted_at.is_(None))
        )
        >= settings().max_episodes
    ):
        raise AppError("QUOTA_EXCEEDED", "项目已达到集数限额", 409)
    if db.scalar(
        select(Episode).where(Episode.project_id == project_id, Episode.episode_no == body.episode_no)
    ):
        raise AppError("EDIT_CONFLICT", "该集数已存在", 409)
    episode = Episode(project_id=project_id, **body.model_dump())
    project.updated_at = now()
    db.add(episode)
    db.flush()
    return episode


@router.get("/projects/{project_id}/import-options", response_model=ImportOptions)
def import_options(project_id: str, request: Request):
    from app.api.media import ALLOWED

    project_for(db_for(request), user_for(request).id, project_id)
    config = settings()
    return ImportOptions(
        max_episodes=config.max_episodes, max_file_bytes=config.max_file_bytes, content_types=ALLOWED
    )


@router.post("/projects/{project_id}/episodes/batch", response_model=list[EpisodeOutput], status_code=201)
def create_episodes_batch(project_id: str, body: BatchEpisodesInput, request: Request):
    from app.api.media import check_episode_uploadable
    from app.models.tables import AnalysisRun

    db, user = db_for(request), user_for(request)
    project_for(db, user.id, project_id, True)
    existing = {
        episode.episode_no: episode
        for episode in db.scalars(
            select(Episode)
            .where(Episode.project_id == project_id, Episode.deleted_at.is_(None))
            .with_for_update()
        )
    }
    numbers = [item.episode_no for item in body.items]
    if len(set(numbers)) != len(numbers):
        raise AppError("EDIT_CONFLICT", "同一批次不能使用重复集数，请调整后重试", 409)
    new_count = sum(item.episode_no not in existing for item in body.items)
    if len(existing) + new_count > settings().max_episodes:
        raise AppError("QUOTA_EXCEEDED", f"项目最多 {settings().max_episodes} 集，请减少文件数量", 409)
    # Validate the whole batch before inserting anything. The transaction and project lock
    # serialize concurrent reservations; middleware replays a lost response by request key.
    for item in body.items:
        episode = existing.get(item.episode_no)
        if item.episode_id is not None and (not episode or episode.id != item.episode_id):
            raise AppError("EDIT_CONFLICT", "已有剧集已变化，请重新核对集数", 409)
        if episode:
            if item.episode_id != episode.id:
                raise AppError("EDIT_CONFLICT", f"第 {item.episode_no} 集已存在，请选择其他集数", 409)
            check_episode_uploadable(db, episode)
            if (
                episode.current_script_id
                or episode.current_version_id
                or episode.duration_ms
                or db.scalar(
                    select(AnalysisRun.id).where(
                        AnalysisRun.episode_id == episode.id,
                        AnalysisRun.state.not_in(
                            ["ready", "ready_auto", "ready_with_issues", "failed", "cancelled", "blocked"]
                        ),
                    )
                )
            ):
                raise AppError("EDIT_CONFLICT", f"第 {item.episode_no} 集正在处理或已有内容", 409)
    result = []
    for item in body.items:
        episode = existing.get(item.episode_no)
        if episode is None:
            episode = Episode(project_id=project_id, episode_no=item.episode_no, title=item.title)
            db.add(episode)
        result.append(episode)
    db.flush()
    return result


@router.get("/health/live")
def live():
    return {"status": "alive"}


@router.get("/health/ready")
def ready(request: Request):
    db_for(request).execute(text("SELECT 1"))
    Redis.from_url(settings().redis_url, socket_connect_timeout=2, socket_timeout=2).ping()
    return {"status": "ready"}
