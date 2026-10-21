from typing import Literal
from fastapi import APIRouter, Request
from sqlalchemy import select, or_
from app.api.dependencies import db_for, user_for, episode_for
from app.errors import AppError
from app.models import tables as t
from app.schemas.api import (
    EditSegment,
    ResolveInput,
    SplitSegment,
    MergeSegments,
    CurrentRevision,
    CreateAction,
)
from app.schemas.script import Evidence, Verification, Segment, Scene, ReviewIssue, Character, uid
from app.schemas.current import CurrentScriptOutput, ScriptDelta, current_view, current_delta
from app.pipelines.persistence import current_script, save_edit, canonical_character
from app.workers.runtime import TERMINAL
from app.verification.engine import expand_scenes

router = APIRouter(prefix="/api/v1")


def writable(request, episode_id, revision=None):
    db = db_for(request)
    episode = episode_for(db, user_for(request).id, episode_id, True)
    active = db.scalar(
        select(t.AnalysisRun.id).where(
            t.AnalysisRun.episode_id == episode_id,
            t.AnalysisRun.kind.in_(["analyze", "range"]),
            or_(t.AnalysisRun.state.not_in(TERMINAL), t.AnalysisRun.lease_owner.is_not(None)),
        )
    )
    if active:
        raise AppError("GENERATION_ACTIVE", "本集正在生成，完成后可继续编辑", 409)
    script = current_script(db, episode)
    if not script:
        raise AppError("SCRIPT_NOT_READY", "剧本尚未生成", 409)
    if revision is not None and script.revision != revision:
        raise AppError("EDIT_CONFLICT", "当前稿已被其他窗口修改，请刷新后重试", 409)
    return db, episode, script


def segment_for(script, segment_id):
    segment = next((s for s in script.segments if s.id == segment_id), None)
    if not segment:
        raise AppError("NOT_FOUND", "片段不存在", 404)
    return segment


def human_evidence(script, segment, user_id, text):
    item = Evidence(
        kind="user",
        start_ms=segment.start_ms,
        end_ms=segment.end_ms,
        text=text,
        metadata={"editor": user_id, "decided_at": t.now().isoformat()},
    )
    script.evidence.append(item)
    segment.evidence_ids.append(item.id)


def assign_character(db, episode, script, character_id):
    if character_id is None:
        return None
    row = canonical_character(db, episode.project_id, character_id)
    if row.deleted_at:
        raise AppError("NOT_FOUND", "角色已删除", 404)
    if row.id not in {c.id for c in script.characters}:
        script.characters.append(
            Character(
                id=row.id,
                name=row.display_name,
                aliases=row.aliases_json,
                description=row.description,
            )
        )
    return row.id


@router.post("/episodes/{episode_id}/segments/{segment_id}/split", response_model=CurrentScriptOutput)
def split_segment(episode_id: str, segment_id: str, body: SplitSegment, request: Request):
    db, episode, script = writable(request, episode_id, body.expected_revision)
    segment = segment_for(script, segment_id)
    if segment.type != "dialogue" or body.split_at >= len(segment.text):
        raise AppError("INVALID_SPLIT", "请在对白文字中间选择拆分位置", 422)
    if not segment.start_ms < body.boundary_ms < segment.end_ms:
        raise AppError("INVALID_SPLIT", "拆分时间必须在原片段内部", 422)
    second_character_id = assign_character(db, episode, script, body.second_character_id)
    first, second = segment.text[: body.split_at].rstrip(), segment.text[body.split_at :].lstrip()
    if not first or not second:
        raise AppError("INVALID_SPLIT", "拆分后的两段对白都不能为空", 422)
    before = segment.model_dump()
    following = segment.model_copy(
        deep=True,
        update={
            "id": uid(),
            "start_ms": body.boundary_ms,
            "text": second,
            "character_id": second_character_id,
            "delivery": body.second_delivery or segment.delivery,
            "edit_version": 1,
        },
    )
    segment.text, segment.end_ms = first, body.boundary_ms
    segment.delivery = body.first_delivery or segment.delivery
    segment.edit_version += 1
    for item in (segment, following):
        item.human_locked, item.timing_quality = False, "estimated"
        item.verification = Verification(
            status="unverified" if script.workflow_mode == "subtitle_timeline" else "needs_review",
            reasons=["user_split_speaker"],
            requires_human_review=script.workflow_mode != "subtitle_timeline" or item.delivery == "unknown",
        )
        human_evidence(script, item, user_for(request).id, item.text)
        script.evidence[-1].metadata.update(
            {
                "action": "split_speaker",
                "split_from_segment_id": segment.id,
                "original_full_text": before["text"],
                "boundary_ms": body.boundary_ms,
                "note": body.note,
                "role_confirmed_by_user": bool(item.character_id),
                "complete_segment_verified": False,
                "delivery_before": before["delivery"],
                "delivery_after": item.delivery,
            }
        )
    script.segments.append(following)
    script.segments.sort(key=lambda s: (s.start_ms, s.end_ms))
    for item in script.review_issues:
        if segment.id in item.segment_ids and item.status != "resolved":
            item.segment_ids.append(following.id)
    if script.workflow_mode != "subtitle_timeline":
        script.review_issues.append(
            ReviewIssue(
                kind="speaker_boundary_review",
                start_ms=before["start_ms"],
                end_ms=before["end_ms"],
                segment_ids=[segment.id, following.id],
                evidence_ids=[segment.evidence_ids[-1], following.evidence_ids[-1]],
            )
        )
    save_edit(db, episode, script, before, [segment, following], user_for(request).id, "人工拆分对白与说话人")
    return current_view(script)


@router.patch(
    "/episodes/{episode_id}/segments/{segment_id}", response_model=CurrentScriptOutput | ScriptDelta
)
def edit(
    episode_id: str,
    segment_id: str,
    body: EditSegment,
    request: Request,
    response_mode: Literal["full", "delta"] = "full",
):
    db, episode, script = writable(request, episode_id, body.expected_revision)
    previous = current_view(script) if response_mode == "delta" else None
    segment = segment_for(script, segment_id)
    before = segment.model_dump()
    changes = body.model_dump(exclude_unset=True, exclude={"expected_revision", "confirm", "scene"})
    for key, value in changes.items():
        if value is not None or key == "character_id":
            setattr(segment, key, value)
    if segment.type != "dialogue" and segment.delivery != "spoken":
        raise AppError("INVALID_DELIVERY", "发声方式仅用于对白条目", 422)
    segment.character_id = assign_character(db, episode, script, segment.character_id)
    if not 0 <= segment.start_ms < segment.end_ms <= script.duration_ms:
        raise AppError("INVALID_TIMELINE", "时间必须在视频时长内且结束晚于开始", 422)
    if segment.start_ms != before["start_ms"] or segment.end_ms != before["end_ms"]:
        segment.timing_quality = "manual"
    segment.human_locked = False
    segment.edit_version += 1
    segment.verification = Verification(
        status="human_verified"
        if body.confirm
        else ("unverified" if script.workflow_mode == "subtitle_timeline" else "needs_review"),
        reasons=["user_confirmed" if body.confirm else "manual_edit_unconfirmed"],
        requires_human_review=not body.confirm
        and (script.workflow_mode != "subtitle_timeline" or segment.delivery == "unknown"),
        last_verified_run_id=script.run_id,
    )
    human_evidence(script, segment, user_for(request).id, segment.text)
    script.evidence[-1].metadata.update(
        {"delivery_before": before["delivery"], "delivery_after": segment.delivery}
    )
    if body.scene:
        scene = next(s for s in script.scenes if s.id == segment.scene_id)
        original_scene = scene.model_dump()
        if body.scene.end_ms > script.duration_ms or any(
            s.scene_id == scene.id and not body.scene.start_ms <= s.start_ms < s.end_ms <= body.scene.end_ms
            for s in script.segments
        ):
            raise AppError("INVALID_SCENE", "场次时间必须覆盖本场全部条目，并在视频时长内", 422)
        scene.heading, scene.summary = body.scene.heading, body.scene.summary
        scene.start_ms, scene.end_ms = body.scene.start_ms, body.scene.end_ms
        script.evidence[-1].metadata.update(
            {"scene_before": original_scene, "scene_after": scene.model_dump()}
        )
    expand_scenes(script)
    save_edit(db, episode, script, before, segment, user_for(request).id, "人工修改片段")
    result = current_view(script)
    return current_delta(previous, result) if previous else result


@router.post("/review-issues/{issue_id}/resolve", response_model=CurrentScriptOutput)
@router.post("/episodes/{episode_id}/review-issues/{issue_id}/resolve", response_model=CurrentScriptOutput)
def resolve(issue_id: str, body: ResolveInput, request: Request, episode_id: str | None = None):
    db = db_for(request)
    if episode_id is None:
        row = db.get(t.ReviewIssue, issue_id)
        if not row:
            raise AppError("NOT_FOUND", "问题不存在", 404)
        episode_id = row.episode_id
    db, episode, script = writable(request, episode_id, body.expected_revision)
    item = next((i for i in script.review_issues if i.id == issue_id), None)
    if not item:
        raise AppError("EDIT_CONFLICT", "该问题已不在当前稿中，请刷新", 409)
    segment = segment_for(script, item.segment_ids[0]) if item.segment_ids else None
    before = segment.model_dump() if segment else {}
    if body.action == "unresolved":
        item.status = "unresolved"
    elif body.action == "confirm_no_dialogue":
        if segment or item.kind != "possible_missing_dialogue":
            raise AppError("INVALID_RESOLUTION", "此操作只用于无片段的语音遗漏线索", 422)
        item.status = "resolved"
    else:
        if body.action == "edit_manually":
            if not body.text:
                raise AppError("INVALID_RESOLUTION", "请填写人工修订内容", 422)
            text = body.text
        else:
            kind = {"adopt_omni": "omni", "adopt_asr": "asr", "adopt_subtitle": "subtitle"}[body.action]
            source = next((e for e in script.evidence if e.id in item.evidence_ids and e.kind == kind), None)
            if not source:
                raise AppError("INVALID_RESOLUTION", "该问题没有此来源证据", 422)
            if (
                kind == "asr"
                and segment
                and (
                    source.metadata.get("alignment", {}).get("spans_multiple_turns")
                    or any(
                        other.id != segment.id
                        and other.type == "dialogue"
                        and other.character_id
                        and other.character_id != segment.character_id
                        and min(other.end_ms, source.end_ms) - max(other.start_ms, source.start_ms) > 150
                        for other in script.segments
                    )
                )
            ):
                raise AppError(
                    "ASR_MULTI_TURN",
                    "此 ASR 长句跨越多个人物轮次，请先拆分或手动选取对应文字，不能整句采用",
                    422,
                )
            text = source.text
        if segment is None:
            scene = next((s for s in script.scenes if s.start_ms <= item.start_ms < s.end_ms), None)
            if scene is None:
                scene = Scene(
                    id=uid(),
                    index=len(script.scenes) + 1,
                    start_ms=item.start_ms,
                    end_ms=item.end_ms,
                    heading="UNKNOWN",
                )
                script.scenes.append(scene)
            segment = Segment(
                id=uid(),
                scene_id=scene.id,
                type="dialogue",
                text=text,
                original_text="",
                start_ms=item.start_ms,
                end_ms=item.end_ms,
                timing_quality="manual",
                evidence_ids=list(item.evidence_ids),
            )
            script.segments.append(segment)
            item.segment_ids = [segment.id]
        segment.text = text
        segment.human_locked = False
        segment.edit_version += 1
        item.status = "resolved"
    item.resolution = {
        "action": body.action,
        "editor": user_for(request).id,
        "decided_at": t.now().isoformat(),
        "before": before,
        "after_text": segment.text if segment else None,
    }
    if segment:
        remaining = [
            i for i in script.review_issues if segment.id in i.segment_ids and i.status != "resolved"
        ]
        segment.verification = Verification(
            status="needs_review" if remaining else "human_verified",
            reasons=["remaining_review_issues"] if remaining else ["user_confirmed"],
            requires_human_review=bool(remaining),
        )
        human_evidence(script, segment, user_for(request).id, segment.text)
        if body.action == "unresolved":
            segment.edit_version += 1
    expand_scenes(script)
    save_edit(db, episode, script, before, segment, user_for(request).id, "人工问题决策")
    return current_view(script)


@router.post("/episodes/{episode_id}/segment-merges", response_model=CurrentScriptOutput)
def merge_segments(episode_id: str, body: MergeSegments, request: Request):
    db, episode, script = writable(request, episode_id, body.expected_revision)
    selected = set(body.segment_ids)
    ordered = sorted(script.segments, key=lambda s: (s.start_ms, s.end_ms))
    indices = [i for i, segment in enumerate(ordered) if segment.id in selected]
    if len(selected) != 2 or len(indices) != 2 or indices[1] != indices[0] + 1:
        raise AppError("INVALID_MERGE", "只能合并相邻对白，中间不能夹其他条目", 422)
    first, second = [ordered[i] for i in indices]
    if (
        first.type != "dialogue"
        or second.type != "dialogue"
        or first.scene_id != second.scene_id
        or not first.character_id
        or first.character_id != second.character_id
        or first.delivery != second.delivery
        or first.delivery == "unknown"
    ):
        raise AppError(
            "INVALID_MERGE", "只能合并同一场次、同一角色且发声方式一致的相邻对白；请先确认发声方式", 422
        )
    before = [first.model_dump(), second.model_dump()]
    first.text = first.text + "\n" + second.text
    first.original_text = first.original_text + "\n" + second.original_text
    first.start_ms, first.end_ms = min(first.start_ms, second.start_ms), max(first.end_ms, second.end_ms)
    first.evidence_ids = list(dict.fromkeys([*first.evidence_ids, *second.evidence_ids]))
    first.verification = Verification(reasons=["manual_merge_unconfirmed"])
    first.edit_version += 1
    script.segments = [s for s in script.segments if s.id != second.id]
    for issue in script.review_issues:
        issue.segment_ids = list(
            dict.fromkeys(first.id if sid == second.id else sid for sid in issue.segment_ids)
        )
    human_evidence(script, first, user_for(request).id, first.text)
    script.evidence[-1].metadata.update({"action": "merge", "original_segments": before})
    expand_scenes(script)
    save_edit(db, episode, script, before, first, user_for(request).id, "合并对白")
    return current_view(script)


@router.post("/episodes/{episode_id}/actions", response_model=CurrentScriptOutput)
def create_action(episode_id: str, body: CreateAction, request: Request):
    db, episode, script = writable(request, episode_id, body.expected_revision)
    scene = next((s for s in script.scenes if s.id == body.scene_id), None)
    if not scene or not scene.start_ms <= body.start_ms < body.end_ms <= scene.end_ms:
        raise AppError("INVALID_SCENE", "动作时间必须在所选场次和视频范围内", 422)
    if not body.text.strip():
        raise AppError("INVALID_ACTION", "请填写原片中可观察的动作", 422)
    segment = Segment(
        id=uid(),
        scene_id=scene.id,
        type="action",
        character_id=assign_character(db, episode, script, body.character_id),
        text=body.text.strip(),
        original_text="",
        start_ms=body.start_ms,
        end_ms=body.end_ms,
        timing_quality="manual",
        verification=Verification(reasons=["manual_action_unconfirmed"]),
    )
    human_evidence(script, segment, user_for(request).id, segment.text)
    script.evidence[-1].metadata["action"] = "create_action"
    script.segments.append(segment)
    script.segments.sort(key=lambda s: (s.start_ms, s.end_ms))
    save_edit(db, episode, script, {}, segment, user_for(request).id, "人工补充可见动作")
    return current_view(script)


@router.delete("/episodes/{episode_id}/segments/{segment_id}", response_model=CurrentScriptOutput)
def delete_segment(episode_id: str, segment_id: str, body: CurrentRevision, request: Request):
    db, episode, script = writable(request, episode_id, body.expected_revision)
    segment = segment_for(script, segment_id)
    human_evidence(script, segment, user_for(request).id, segment.text)
    script.evidence[-1].metadata.update({"action": "delete", "original_segment": segment.model_dump()})
    script.segments = [s for s in script.segments if s.id != segment_id]
    script.review_issues = [i for i in script.review_issues if segment_id not in i.segment_ids]
    save_edit(db, episode, script, segment.model_dump(), None, user_for(request).id, "删除条目")
    return current_view(script)


class RestoreCurrent(CurrentRevision):
    scenes: list[Scene]
    segments: list[dict]
    review_issues: list[ReviewIssue]


@router.patch("/episodes/{episode_id}/current-script", response_model=CurrentScriptOutput)
def restore_current(episode_id: str, body: RestoreCurrent, request: Request):
    db, episode, script = writable(request, episode_id, body.expected_revision)
    from app.schemas.current import CurrentSegment

    script.scenes = body.scenes
    restored = [CurrentSegment.model_validate(s).model_dump() for s in body.segments]
    script.segments = [Segment.model_validate(s) for s in restored]
    for segment in script.segments:
        segment.character_id = assign_character(db, episode, script, segment.character_id)
    script.review_issues = body.review_issues
    try:
        script = type(script).model_validate(script.model_dump())
    except ValueError:
        raise AppError("INVALID_CURRENT_SCRIPT", "条目、场次、时间或来源引用不完整，无法恢复", 422)
    save_edit(db, episode, script, {}, None, user_for(request).id, "会话撤销或重做")
    return current_view(script)


class ReviewCompletion(CurrentRevision):
    completed: bool = True


@router.post("/episodes/{episode_id}/review-completion")
def review_completion(episode_id: str, body: ReviewCompletion, request: Request):
    db, episode, script = writable(request, episode_id, body.expected_revision)
    episode.review_completed_at = t.now() if body.completed else None
    episode.updated_at = t.now()
    db.get(t.Project, episode.project_id).updated_at = t.now()
    return {"episode_id": episode.id, "completed_at": episode.review_completed_at}
