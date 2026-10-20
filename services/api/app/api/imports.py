from urllib.parse import urlsplit
from fastapi import APIRouter, Request
from app.api.dependencies import db_for, user_for, episode_for, project_for
from app.api.analysis import create_job
from app.api.media import check_episode_uploadable
from app.config import settings
from app.errors import AppError
from app.importers.resolvers import resolve, unseal, masked_url
from app.importers.network import validate_url
from app.models.tables import URLImport
from app.schemas.api import URLInput, ImportInput
from app.schemas.script import StrictModel
from pydantic import Field
from app.models.tables import Episode

router = APIRouter(prefix="/api/v1")


class ProjectLinkImport(StrictModel):
    source_ref: str
    title: str = Field(default="", max_length=200)
    expected_token: str


@router.post("/projects/{project_id}/link-imports")
def project_link_import(project_id: str, body: ProjectLinkImport, request: Request):
    from app.api.import_workspace import episodes_for, order_token, manifest

    db, user = db_for(request), user_for(request)
    project = project_for(db, user.id, project_id, True)
    episodes = episodes_for(db, project_id)
    if order_token(episodes) != body.expected_token:
        raise AppError("ORDER_CONFLICT", "素材列表已变化，请载入最新列表后再导入", 409)
    if len(episodes) >= settings().max_episodes:
        raise AppError("QUOTA_EXCEEDED", "项目已达到集数限额", 409)
    # Park after the visible sequence; explicit arrangement still determines final order.
    used = {e.episode_no for e in episodes}
    number = next(n for n in range(1, 1001) if n not in used)
    episode = Episode(project_id=project_id, episode_no=number, title=body.title.strip())
    db.add(episode)
    db.flush()
    result = import_episode(ImportInput(episode_id=episode.id, source_ref=body.source_ref), request)
    project.updated_at = episode.updated_at
    return {**result, "manifest": manifest(db, project)}


@router.post("/imports/resolve")
def preview(body: URLInput, request: Request):
    return resolve(body.url, user_for(request).id, settings())


@router.post("/imports")
def import_episode(body: ImportInput, request: Request):
    db, user = db_for(request), user_for(request)
    config = settings()
    episode = episode_for(db, user.id, body.episode_id, True)
    check_episode_uploadable(db, episode)
    url = unseal(body.source_ref, user.id, config)
    validate_url(url, [h.strip() for h in config.direct_media_hosts.split(",") if h.strip()])
    record = URLImport(
        owner_id=user.id,
        episode_id=episode.id,
        source_url_masked=masked_url(url),
        source_host=urlsplit(url).hostname,
        source_ref=body.source_ref,
        resolver="direct_media",
    )
    db.add(record)
    db.flush()
    job = create_job(db, user.id, episode, "import", {"import_id": record.id})
    return {**job, "import_id": record.id}


@router.get("/imports/{import_id}")
def import_status(import_id: str, request: Request):
    record = db_for(request).get(URLImport, import_id)
    if not record or record.owner_id != user_for(request).id:
        raise AppError("NOT_FOUND", "导入任务不存在", 404)
    episode_for(db_for(request), record.owner_id, record.episode_id)
    return {
        "id": record.id,
        "state": record.state,
        "reason_code": record.reason_code,
        "source_host": record.source_host,
    }
