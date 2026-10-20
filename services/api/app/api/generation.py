"""Authenticated SSE snapshots, independent from the model connection and request session."""

import asyncio
import json
import time
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import sessionmaker
from starlette.concurrency import run_in_threadpool
from app.api.dependencies import db_for, user_for
from app.api.analysis import job_for
from app.auth.service import authenticate
from app.errors import AppError, display_error
from app.models import tables as t
from app.workers.runtime import TERMINAL
from app.exporters.screenplay import scene_heading, clean_action

router = APIRouter(prefix="/api/v1")


def generation_snapshot(db, owner_id, job_id):
    job = job_for(db, owner_id, job_id)
    preview = db.get(t.GenerationPreview, job_id)
    payload = preview.payload.copy() if preview else None
    if payload:
        payload = {k: v for k, v in payload.items() if k not in {"version_id", "candidate_only"}}
        episode = db.get(t.Episode, job.episode_id)
        payload["scenes"] = [
            {
                **s,
                "display_heading": scene_heading(
                    s.get("heading") if isinstance(s.get("heading"), str) else "",
                    episode.episode_no,
                    s.get("index") if isinstance(s.get("index"), int) and s["index"] > 0 else i,
                )[0],
            }
            for i, s in enumerate(payload.get("scenes", []), 1)
        ]
        payload["segments"] = [
            {**s, "text": clean_action(s.get("text", ""))} if s.get("type") == "action" else s
            for s in payload.get("segments", [])
        ]
        payload["segments"] = [
            {k: v for k, v in s.items() if k not in {"human_locked", "edit_version"}}
            for s in payload["segments"]
        ]
    return {
        "job_id": job.id,
        "state": job.state,
        "stage": job.current_stage,
        "error": display_error(job.error_json),
        "terminal": job.state in TERMINAL,
        "result_current_script_id": job.config_json.get("result_current_script_id"),
        "result_revision": job.config_json.get("result_revision"),
        "revision": preview.revision if preview else 0,
        "preview": payload,
    }


@router.get("/jobs/{job_id}/preview")
def preview(job_id: str, request: Request):
    return generation_snapshot(db_for(request), user_for(request).id, job_id)


@router.get("/jobs/{job_id}/events")
def events(job_id: str, request: Request):
    owner = user_for(request).id
    job_for(db_for(request), owner, job_id)
    factory = sessionmaker(bind=db_for(request).get_bind(), expire_on_commit=False)
    token = request.cookies.get("r2s_session")

    def read():
        with factory() as db:
            # Revalidate auth and project membership on every read, including revocation/deletion.
            user, _ = authenticate(db, token)
            return generation_snapshot(db, user.id, job_id)

    async def stream():
        last, heartbeat = None, time.monotonic()
        while not await request.is_disconnected():
            try:
                snapshot = await run_in_threadpool(read)
            except AppError as e:
                yield (
                    "event: unavailable\ndata: "
                    + json.dumps({"code": e.code, "message": e.message}, ensure_ascii=False)
                    + "\n\n"
                )
                break
            marker = (snapshot["revision"], snapshot["state"], snapshot["stage"])
            if marker != last:
                yield "event: preview\ndata: " + json.dumps(snapshot, ensure_ascii=False) + "\n\n"
                last = marker
            elif time.monotonic() - heartbeat >= 10:
                yield ": heartbeat\n\n"
                heartbeat = time.monotonic()
            if snapshot["terminal"]:
                break
            await asyncio.sleep(0.4)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )
