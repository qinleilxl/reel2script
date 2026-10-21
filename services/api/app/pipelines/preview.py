"""Durable latest preview; clients reconnect without starting another model request."""

import time
from sqlalchemy import select
from app.models import tables as t
from app.errors import AppError
from app.providers.partial_json import partial_draft
from app.time_utils import as_utc


class PreviewWriter:
    def __init__(self, lease, context):
        self.lease, self.context = lease, context
        self.parts, self.last_write = {}, 0.0
        self.last_parse = None
        self.last_chunk = None
        self.payload = {
            "phase": "starting",
            "characters": [],
            "scenes": [],
            "segments": [],
            "timing_ready_ids": [],
        }

    def save(self, force=False):
        if not force and time.monotonic() - self.last_write < 0.35:
            return
        self.lease.check()
        with self.lease.factory() as db:
            run = db.scalar(
                select(t.AnalysisRun).where(t.AnalysisRun.id == self.lease.run_id).with_for_update()
            )
            if (
                not run
                or run.lease_owner != self.lease.owner
                or not run.lease_expires_at
                or as_utc(run.lease_expires_at) <= t.now()
                or run.cancel_requested_at
            ):
                raise AppError("LEASE_LOST", "任务已移交或取消，停止发布预览", 409)
            row = db.get(t.GenerationPreview, run.id)
            if row is None:
                row = t.GenerationPreview(run_id=run.id, revision=0, payload={})
                db.add(row)
            row.payload = self.payload.copy()
            row.revision += 1
            row.updated_at = t.now()
            db.commit()
        self.last_write = time.monotonic()

    def state(self, phase, **values):
        self.payload = {**self.payload, "phase": phase, **values}
        self.save(force=True)

    def delta(self, content, index, offset):
        # Throttle before parsing the growing JSON, not only before writing SQL.
        # The first delta of each chunk is immediate; draft() flushes the final result.
        now = time.monotonic()
        if self.last_chunk == index and self.last_parse is not None and now - self.last_parse < 0.35:
            return
        self.last_parse, self.last_chunk = now, index
        draft = partial_draft(content)
        self.parts[index] = (draft, offset)
        people, scenes, segments = [], [], []
        for part, start in self.parts.values():
            people.extend({**c, "id": f"part-{start}:{c.get('id', '')}"} for c in part["characters"])
            for scene in part["scenes"]:
                scenes.append({**scene, "id": f"part-{start}:{scene.get('id', '')}"})
            for segment in part["segments"]:
                if segment.get("type") not in ("dialogue", "action", "narration"):
                    continue
                segments.append(
                    {
                        **segment,
                        "id": f"part-{start}:{segment.get('id', len(segments))}",
                        "scene_id": f"part-{start}:{segment.get('scene_id', '')}",
                        "delivery": segment.get("delivery")
                        if segment.get("delivery") in ("spoken", "inner_monologue", "voice_over", "unknown")
                        else "unknown" if segment.get("type") == "dialogue" else "spoken",
                        "character_id": f"part-{start}:{segment['character_id']}"
                        if segment.get("character_id") and not segment.get("speaker_uncertain")
                        else None,
                    }
                )
        self.payload = {
            **self.payload,
            "phase": "writing",
            "characters": people,
            "scenes": scenes,
            "segments": segments,
            "chunk_index": index,
            "timing_ready_ids": [],
        }
        self.save()

    def draft(self, draft):
        data = draft.model_dump()
        for segment in data["segments"]:
            if segment.get("speaker_uncertain"):
                segment["character_id"] = None
        self.payload = {**self.payload, **data, "phase": "aligning", "timing_ready_ids": []}
        self.save(force=True)

    def mapped(self, script, processed_ms, duration_ms, final=False):
        self.payload = {
            **self.payload,
            "phase": "aligned" if final else "aligning",
            "characters": [c.model_dump() for c in script.characters],
            "scenes": [s.model_dump() for s in script.scenes],
            "segments": [s.model_dump() for s in script.segments],
            "timing_ready_ids": script.verification_summary.get("subtitle_anchored_segment_ids", []),
            "processed_ms": processed_ms,
            "duration_ms": duration_ms,
        }
        self.save(force=True)
