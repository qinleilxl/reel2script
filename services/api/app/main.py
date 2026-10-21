import hashlib
import hmac
import json
import logging
import uuid
import time
from datetime import timedelta
from starlette.concurrency import run_in_threadpool
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from app.config import settings
from app.db import session_factory
from app.errors import AppError
from app.auth.service import authenticate
from app.models.tables import Idempotency, User, now
from app.time_utils import as_utc
from app.workers.maintenance import EXPIRED_REPLAY
from app.api.core import router

log = logging.getLogger("reel2script")
if not log.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
log.setLevel(logging.INFO)
log.propagate = False


def error_response(error, request_id):
    return JSONResponse(
        status_code=error.status,
        content={
            "error": {
                "code": error.code,
                "message": error.message,
                "retryable": error.retryable,
                "request_id": request_id,
            }
        },
    )


def create_app():
    config = settings()
    app = FastAPI(
        title="Reel2Script Studio",
        version="2.1",
        docs_url=None if config.app_env == "production" else "/docs",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[config.public_web_origin],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Idempotency-Key", "X-CSRF-Token", "If-Match"],
    )

    @app.exception_handler(AppError)
    async def app_error(request, error):
        return error_response(error, request.state.request_id)

    @app.middleware("http")
    async def transaction(request: Request, call_next):
        started = time.monotonic()
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id

        def completed(response):
            log.info(
                "http_completed request_id=%s method=%s route=%s status=%s elapsed_ms=%s",
                request_id,
                request.method,
                getattr(request.scope.get("route"), "path", "unmatched"),
                response.status_code,
                round((time.monotonic() - started) * 1000),
            )
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Cache-Control"] = "no-store"
            return response

        try:
            with session_factory()() as db:
                request.state.db = db
                request.state.user = None
                write = request.method in ("POST", "PATCH", "DELETE", "PUT")
                public = request.url.path in (
                    "/api/v1/auth/login",
                    "/api/v1/health/live",
                    "/api/v1/health/ready",
                    "/health/live",
                    "/health/ready",
                    "/openapi.json",
                    "/docs",
                    "/docs/oauth2-redirect",
                )
                if request.method != "OPTIONS" and not public:
                    user, session = await run_in_threadpool(
                        authenticate, db, request.cookies.get("r2s_session")
                    )
                    request.state.user, request.state.session = user, session
                    if write:
                        if not hmac.compare_digest(
                            request.headers.get("X-CSRF-Token", ""), session.csrf_token
                        ):
                            raise AppError("CSRF_FAILED", "请求验证失败，请刷新登录状态", 403)
                        await run_in_threadpool(
                            db.scalar, select(User).where(User.id == user.id).with_for_update(key_share=True)
                        )
                if write:
                    if request.headers.get("Origin") != config.public_web_origin:
                        raise AppError("CSRF_FAILED", "来源验证失败", 403)
                    body = await request.body()
                    if len(body) > 1024 * 1024:
                        raise AppError("PAYLOAD_TOO_LARGE", "API 请求体过大；视频请直传私有存储", 413)
                    key = request.headers.get("Idempotency-Key", "")
                    if not 1 <= len(key) <= 150:
                        raise AppError("IDEMPOTENCY_REQUIRED", "写入请求需要 Idempotency-Key", 400)
                    request_hash = hashlib.sha256(
                        request.method.encode()
                        + request.url.path.encode()
                        + (b"?" + request.url.query.encode() if request.url.query else b"")
                        + body
                    ).hexdigest()
                    if request.state.user:
                        cached = await run_in_threadpool(db.get, Idempotency, (request.state.user.id, key))
                        if cached:
                            if cached.request_hash != request_hash:
                                raise AppError("IDEMPOTENCY_CONFLICT", "同一请求键不能用于不同内容", 409)
                            if cached.expires_at and as_utc(cached.expires_at) <= now():
                                return completed(JSONResponse(EXPIRED_REPLAY, status_code=410))
                            return completed(JSONResponse(cached.response, status_code=cached.status_code))
                response = await call_next(request)
                if response.status_code < 400:
                    if write and request.state.user and request.url.path != "/api/v1/auth/logout":
                        content = b"".join([chunk async for chunk in response.body_iterator])
                        db.add(
                            Idempotency(
                                owner_id=request.state.user.id,
                                key=key,
                                request_hash=request_hash,
                                response=json.loads(content),
                                status_code=response.status_code,
                                expires_at=now() + timedelta(days=config.edit_replay_retention_days)
                                if request.method == "PATCH" and "/segments/" in request.url.path
                                else None,
                            )
                        )
                        response = Response(
                            content,
                            status_code=response.status_code,
                            headers=dict(response.headers),
                            media_type="application/json",
                        )
                    await run_in_threadpool(db.commit)
                else:
                    await run_in_threadpool(db.rollback)
                return completed(response)
        except AppError as error:
            return completed(error_response(error, request_id))
        except IntegrityError:
            return completed(
                error_response(AppError("EDIT_CONFLICT", "数据已发生变化，请刷新后重试", 409), request_id)
            )
        except Exception as error:
            # Never log exception messages containing signed URLs or provider content.
            log.error("request_failed request_id=%s type=%s", request_id, type(error).__name__)
            return completed(
                error_response(
                    AppError("SERVICE_UNAVAILABLE", "服务暂不可用，请检查服务就绪状态", 503, True), request_id
                )
            )

    from app.api.operations import router as operations_router

    app.include_router(operations_router)
    app.include_router(router)
    from app.api.characters import router as characters_router

    app.include_router(characters_router)
    from app.api.projects import router as projects_router

    app.include_router(projects_router)
    from app.api.images import router as images_router

    app.include_router(images_router)
    from app.api.media import router as media_router

    app.include_router(media_router)
    from app.api.analysis import router as analysis_router

    app.include_router(analysis_router)
    from app.api.series import router as series_router

    app.include_router(series_router)
    from app.api.import_workspace import router as workspace_router

    app.include_router(workspace_router)
    from app.api.generation import router as generation_router

    app.include_router(generation_router)
    from app.api.editing import router as editing_router

    app.include_router(editing_router)
    from app.api.imports import router as imports_router
    from app.api.exports import router as exports_router

    app.include_router(imports_router)
    app.include_router(exports_router)
    app.add_api_route("/health/live", lambda: {"status": "alive"}, methods=["GET"])
    from app.api.core import ready

    app.add_api_route("/health/ready", ready, methods=["GET"])
    return app


app = create_app()
