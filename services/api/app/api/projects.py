"""SQL summaries keep list requests independent of project and script counts."""

from fastapi import APIRouter, Request, Query
from sqlalchemy import select, func, case, or_, and_
from app.api.dependencies import db_for, user_for, project_for
from app.models import tables as t
from app.schemas.api import ProjectOutput
from app.workers.runtime import TERMINAL
from app.errors import display_error

router = APIRouter(prefix="/api/v1")
MODEL_KINDS = ["analyze", "range"]
WORK_KINDS = ["analyze", "range", "prepare", "import"]


def episode_query(owner_id=None):
    ranked = (
        select(
            t.AnalysisRun.episode_id,
            t.AnalysisRun.id.label("job_id"),
            t.AnalysisRun.state.label("job_state"),
            t.AnalysisRun.error_json.label("job_error"),
            t.AnalysisRun.current_stage.label("job_stage"),
            func.row_number()
            .over(
                partition_by=t.AnalysisRun.episode_id,
                order_by=(t.AnalysisRun.created_at.desc(), t.AnalysisRun.id.desc()),
            )
            .label("rn"),
        )
        .where(t.AnalysisRun.kind.in_(MODEL_KINDS), t.AnalysisRun.owner_id == owner_id if owner_id else True)
        .subquery()
    )
    active = (
        select(t.AnalysisRun.episode_id, func.count().label("active_count"))
        .where(
            t.AnalysisRun.kind.in_(WORK_KINDS),
            t.AnalysisRun.owner_id == owner_id if owner_id else True,
            t.AnalysisRun.state.not_in(TERMINAL),
        )
        .group_by(t.AnalysisRun.episode_id)
        .subquery()
    )
    model_active = (
        select(t.AnalysisRun.episode_id, func.count().label("model_active_count"))
        .where(
            t.AnalysisRun.kind.in_(MODEL_KINDS),
            t.AnalysisRun.owner_id == owner_id if owner_id else True,
            or_(t.AnalysisRun.state.not_in(TERMINAL), t.AnalysisRun.lease_owner.is_not(None)),
        )
        .group_by(t.AnalysisRun.episode_id)
        .subquery()
    )
    return (
        select(
            t.Episode.id,
            t.Episode.project_id,
            t.Episode.episode_no,
            t.Episode.title,
            t.Episode.state,
            t.Episode.source_media_asset_id,
            t.Episode.duration_ms,
            t.Episode.current_script_id,
            t.Episode.review_completed_at,
            t.Episode.updated_at,
            t.CurrentScript.revision,
            t.CurrentScript.dialogue_count,
            t.CurrentScript.pending_count,
            t.CurrentScript.confirmed_count,
            t.MediaAsset.metadata_json.label("media_metadata"),
            ranked.c.job_id,
            ranked.c.job_state,
            ranked.c.job_error,
            ranked.c.job_stage,
            func.coalesce(active.c.active_count, 0).label("active_count"),
            func.coalesce(model_active.c.model_active_count, 0).label("model_active_count"),
        )
        .outerjoin(t.CurrentScript, t.CurrentScript.episode_id == t.Episode.id)
        .outerjoin(
            t.MediaAsset,
            t.MediaAsset.id == t.Episode.source_media_asset_id,
        )
        .outerjoin(ranked, and_(ranked.c.episode_id == t.Episode.id, ranked.c.rn == 1))
        .outerjoin(
            active,
            active.c.episode_id == t.Episode.id,
        )
        .outerjoin(model_active, model_active.c.episode_id == t.Episode.id)
        .where(
            t.Episode.deleted_at.is_(None),
            t.Episode.project_id.in_(select(t.Project.id).where(t.Project.owner_id == owner_id))
            if owner_id
            else True,
        )
    )


def episode_output(row):
    has_script = bool(row.current_script_id)
    failed = row.job_state in {"failed", "blocked", "cancelled"}
    if row.model_active_count:
        label, tone = "正在生成", "working"
    elif has_script and failed:
        label, tone = "剧本可用 · 本次生成失败", "warning"
    elif has_script:
        label, tone = ("校对完成", "ready") if row.review_completed_at else ("待校对", "neutral")
    elif failed:
        label, tone = "生成失败", "warning"
    elif row.active_count:
        label, tone = "准备视频", "working"
    elif row.state in {"failed", "blocked", "cancelled"}:
        label, tone = "视频准备失败", "warning"
    elif row.duration_ms:
        label, tone = "待生成", "neutral"
    elif row.source_media_asset_id:
        label, tone = "视频已上传", "neutral"
    else:
        label, tone = "待导入", "muted"
    metadata = row.media_metadata or {}
    return {
        "id": row.id,
        "project_id": row.project_id,
        "episode_no": row.episode_no,
        "title": row.title,
        "state": row.state,
        "source_media_asset_id": row.source_media_asset_id,
        "duration_ms": row.duration_ms,
        "current_script_id": row.current_script_id,
        "revision": row.revision,
        "review_completed_at": row.review_completed_at,
        "updated_at": row.updated_at,
        "dialogue_count": row.dialogue_count,
        "pending_count": row.pending_count,
        "confirmed_count": row.confirmed_count,
        "filename": metadata.get("original_filename"),
        "source": "link" if metadata.get("import_id") else "upload" if row.source_media_asset_id else None,
        "status_label": label,
        "status_tone": tone,
        "edit_locked": bool(row.model_active_count),
        "latest_generation": {
            "id": row.job_id,
            "state": row.job_state,
            "stage": row.job_stage,
            "error": display_error(row.job_error),
        }
        if row.job_id
        else None,
    }


def summary_query(owner_id=None):
    episodes = episode_query(owner_id).subquery()
    metrics = (
        select(
            episodes.c.project_id,
            func.count().label("episode_count"),
            func.sum(case((episodes.c.current_script_id.is_not(None), 1), else_=0)).label("generated_count"),
            func.sum(case((episodes.c.review_completed_at.is_not(None), 1), else_=0)).label("reviewed_count"),
            func.sum(case((episodes.c.active_count > 0, 1), else_=0)).label("processing_count"),
            func.sum(case((episodes.c.job_state.in_(["failed", "blocked"]), 1), else_=0)).label(
                "failed_count"
            ),
            func.sum(func.coalesce(episodes.c.dialogue_count, 0)).label("dialogue_count"),
        )
        .group_by(episodes.c.project_id)
        .subquery()
    )
    roles = (
        select(t.Character.project_id, func.count().label("character_count"))
        .where(
            t.Character.merged_into_id.is_(None),
            t.Character.project_id.in_(select(t.Project.id).where(t.Project.owner_id == owner_id))
            if owner_id
            else True,
            t.Character.deleted_at.is_(None),
        )
        .group_by(t.Character.project_id)
        .subquery()
    )
    return (
        select(
            t.Project,
            func.coalesce(metrics.c.episode_count, 0).label("episode_count"),
            func.coalesce(metrics.c.generated_count, 0).label("generated_count"),
            func.coalesce(metrics.c.reviewed_count, 0).label("reviewed_count"),
            func.coalesce(metrics.c.processing_count, 0).label("processing_count"),
            func.coalesce(metrics.c.failed_count, 0).label("failed_count"),
            func.coalesce(metrics.c.dialogue_count, 0).label("dialogue_count"),
            func.coalesce(roles.c.character_count, 0).label("character_count"),
        )
        .outerjoin(metrics, metrics.c.project_id == t.Project.id)
        .outerjoin(
            roles,
            roles.c.project_id == t.Project.id,
        )
        .where(t.Project.deleted_at.is_(None))
    )


def project_output(row):
    project = row[0]
    state = (
        "processing"
        if row.processing_count
        else "completed"
        if row.episode_count > 0 and row.reviewed_count == row.episode_count
        else "review"
        if row.generated_count
        else "draft"
    )
    return {
        **ProjectOutput.model_validate(project, from_attributes=True).model_dump(),
        "episode_count": row.episode_count,
        "generated_count": row.generated_count,
        "reviewed_count": row.reviewed_count,
        "processing_count": row.processing_count,
        "failed_count": row.failed_count,
        "dialogue_count": row.dialogue_count,
        "character_count": row.character_count,
        "status": state,
    }


@router.get("/project-summaries")
def project_summaries(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str = "",
    status: str = "",
    genre: str = "",
):
    db, user = db_for(request), user_for(request)
    query = summary_query(user.id).where(t.Project.owner_id == user.id)
    # Filter/page in SQL; stats remain scoped to the owner's complete library.
    columns = query.selected_columns
    project_state = case(
        (columns.processing_count > 0, "processing"),
        (and_(columns.episode_count > 0, columns.reviewed_count == columns.episode_count), "completed"),
        (columns.generated_count > 0, "review"),
        else_="draft",
    )
    aggregate = query.add_columns(project_state.label("project_status")).subquery()
    stats_row = db.execute(
        select(
            func.count().label("total"),
            func.coalesce(func.sum(case((aggregate.c.project_status == "processing", 1), else_=0)), 0).label(
                "processing"
            ),
            func.coalesce(func.sum(case((aggregate.c.project_status == "review", 1), else_=0)), 0).label(
                "review"
            ),
            func.coalesce(func.sum(case((aggregate.c.project_status == "completed", 1), else_=0)), 0).label(
                "completed"
            ),
        ).select_from(aggregate)
    ).one()
    filtered = query
    if search:
        filtered = filtered.where(t.Project.name.icontains(search, autoescape=True))
    if genre:
        filtered = filtered.where(t.Project.genre == genre)
    if status:
        filtered = filtered.where(project_state == status)
    total = db.scalar(select(func.count()).select_from(filtered.subquery()))
    rows = db.execute(
        filtered.order_by(t.Project.updated_at.desc().nullslast(), t.Project.created_at.desc(), t.Project.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    genres = db.scalars(
        select(t.Project.genre)
        .where(t.Project.owner_id == user.id, t.Project.deleted_at.is_(None), t.Project.genre != "")
        .distinct()
        .order_by(t.Project.genre)
    ).all()
    return {
        "items": [project_output(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "stats": dict(stats_row._mapping),
        "genres": genres,
    }


@router.get("/projects/{project_id}/episode-summaries")
def episode_summaries(
    project_id: str,
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    search: str = "",
    status: str = "",
):
    db, user = db_for(request), user_for(request)
    project_for(db, user.id, project_id)
    query = episode_query(user.id).where(t.Episode.project_id == project_id)
    if search:
        query = query.where(t.Episode.title.icontains(search, autoescape=True))
    if status == "missing":
        query = query.where(t.Episode.current_script_id.is_(None))
    elif status == "review":
        query = query.where(t.Episode.current_script_id.is_not(None), t.Episode.review_completed_at.is_(None))
    elif status == "completed":
        query = query.where(t.Episode.review_completed_at.is_not(None))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(t.Episode.episode_no).offset((page - 1) * page_size).limit(page_size))
    return {
        "items": [episode_output(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/projects/{project_id}/overview")
def overview(project_id: str, request: Request):
    from app.api.characters import roles_for, references, role_output

    db, user = db_for(request), user_for(request)
    project_for(db, user.id, project_id)
    summary = db.execute(
        summary_query(user.id).where(t.Project.id == project_id, t.Project.owner_id == user.id)
    ).one()
    episodes = [
        episode_output(row)
        for row in db.execute(
            episode_query(user.id)
            .where(t.Episode.project_id == project_id)
            .order_by(t.Episode.episode_no)
            .limit(5)
        )
    ]
    refs = references(db, project_id)
    roles = [role_output(role, refs) for role in roles_for(db, project_id)[:5]]
    resume_episode_id = db.scalar(
        select(t.Episode.id)
        .where(
            t.Episode.project_id == project_id,
            t.Episode.deleted_at.is_(None),
            t.Episode.current_script_id.is_not(None),
            t.Episode.review_completed_at.is_(None),
        )
        .order_by(t.Episode.episode_no)
        .limit(1)
    )
    return {
        "project": project_output(summary),
        "episodes": episodes,
        "characters": roles,
        "activity": activity_rows(db, project_id, 5),
        "resume_episode_id": resume_episode_id,
    }


def activity_rows(db, project_id, limit=50):
    jobs = db.execute(
        select(t.AnalysisRun, t.Episode.episode_no, t.Episode.title)
        .join(
            t.Episode,
            t.Episode.id == t.AnalysisRun.episode_id,
        )
        .where(t.Episode.project_id == project_id, t.Episode.deleted_at.is_(None))
        .order_by(t.AnalysisRun.updated_at.desc())
        .limit(limit)
    ).all()
    rows = [
        {
            "id": run.id,
            "type": run.kind,
            "episode_no": number,
            "title": title,
            "episode_id": run.episode_id,
            "state": run.state,
            "stage": run.current_stage,
            "at": run.updated_at,
            "error": display_error(run.error_json),
        }
        for run, number, title in jobs
    ]
    edits = db.execute(
        select(
            t.CurrentScript.id,
            t.CurrentScript.episode_id,
            t.CurrentScript.updated_at,
            t.Episode.episode_no,
            t.Episode.title,
        )
        .join(
            t.Episode,
            t.Episode.id == t.CurrentScript.episode_id,
        )
        .where(
            t.Episode.project_id == project_id,
            t.Episode.deleted_at.is_(None),
            t.CurrentScript.updated_by != "system",
        )
        .order_by(t.CurrentScript.updated_at.desc())
        .limit(limit)
    ).all()
    rows += [
        {
            "id": "edit-" + draft.id,
            "type": "edit",
            "episode_no": draft.episode_no,
            "title": draft.title,
            "episode_id": draft.episode_id,
            "state": "ready",
            "stage": None,
            "at": draft.updated_at,
            "error": None,
        }
        for draft in edits
    ]
    role_updates = db.execute(
        select(t.Character.id, t.Character.display_name, t.Character.updated_at)
        .where(
            t.Character.project_id == project_id,
            t.Character.updated_at.is_not(None),
            or_(t.Character.source_type == "manual", t.Character.revision > 1),
        )
        .order_by(t.Character.updated_at.desc())
        .limit(limit)
    ).all()
    rows += [
        {
            "id": "role-" + role.id,
            "type": "role",
            "episode_no": None,
            "title": role.display_name,
            "episode_id": None,
            "state": "ready",
            "stage": None,
            "at": role.updated_at,
            "error": None,
        }
        for role in role_updates
    ]
    return sorted(rows, key=lambda row: row["at"].timestamp(), reverse=True)[:limit]


@router.get("/projects/{project_id}/activity")
def activity(project_id: str, request: Request):
    db, user = db_for(request), user_for(request)
    project_for(db, user.id, project_id)
    return {"items": activity_rows(db, project_id)}
