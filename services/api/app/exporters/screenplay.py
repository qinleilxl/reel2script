"""Deterministic presentation only. Never infer missing scene facts or rewrite source dialogue."""

import re
from app.schemas.screenplay import Screenplay, ScreenplayLine, ScreenplayScene

TIMES = {
    "白天": "日",
    "白昼": "日",
    "日间": "日",
    "日": "日",
    "DAY": "日",
    "夜晚": "夜",
    "晚上": "夜",
    "夜间": "夜",
    "夜": "夜",
    "NIGHT": "夜",
    "清晨": "晨",
    "早晨": "晨",
    "晨": "晨",
    "傍晚": "昏",
    "黄昏": "昏",
    "昏": "昏",
}
SPACES = {
    "外景": "外",
    "室外": "外",
    "外": "外",
    "EXT.": "外",
    "内景": "内",
    "室内": "内",
    "内": "内",
    "INT.": "内",
    "内外": "内外",
    "外内": "外内",
    "INT./EXT.": "内外",
    "EXT./INT.": "外内",
}
LABELS = {"【闪回】", "【闪回结束】"}


def scene_heading(heading, episode_no, scene_no):
    # Recognize explicit tokens only. For example, “日光医院” is a location, not a daytime claim.
    heading = re.sub(r"^\d+-\d+[、,:：]\s*", "", heading.strip())
    tokens = [t for t in re.split(r"[\s、，,：:—–-]+", heading) if t]
    time, space, location = None, None, []
    for token in tokens:
        upper = token.upper()
        if time is None and upper in TIMES:
            time = TIMES[upper]
        elif space is None and upper in SPACES:
            space = SPACES[upper]
        elif upper not in {"UNKNOWN", "未知", "待确认"}:
            location.append(token)
    missing = []
    if not time:
        missing.append("昼夜")
    if not space:
        missing.append("内外景")
    if not location:
        missing.append("地点")
    return (
        f"{episode_no}-{scene_no}、{time or '时间待确认'}、{space or '内外待确认'}、"
        + (" ".join(location) or "地点待确认"),
        missing,
    )


def clean_action(text):
    """Remove production/overlay clauses, preserving visible actor actions and raw snapshots."""
    if "\n" in text:
        return "\n".join(filter(None, (clean_action(line) for line in text.splitlines())))
    clauses = re.findall(r"[^，,。！？；;\n]+[，,。！？；;]?", text)
    kept = []
    for clause in clauses:
        if re.search(
            r"特效|视觉扭曲|转场|慢镜头|慢动作|定格|镜头(?:拉|推|切|摇|移)|画面(?:文字|字幕|叠加|定格)|(?:屏幕|片头|片尾)(?:文字|字幕)|字幕(?:显示|出现|浮现|写着)",
            clause,
        ):
            continue
        # “画面中出现一个人推门” is an observable action, not an overlay.
        kept.append(re.sub(r"^\s*画面(?:中)?(?:出现(?:了)?|浮现(?:出)?|的)?\s*", "", clause))
    return "".join(kept).strip("△ ，,；;\n").rstrip("，,") + (
        "。" if kept and kept[-1].rstrip().endswith(("，", ",")) else ""
    )


def segment_line(segment, names):
    text = segment.text.strip()
    if segment.type == "onscreen_text":
        return ""
    if segment.type == "action":
        text = clean_action(text)
    if not text:
        return ""
    if text in LABELS:
        return text
    if segment.type in ("dialogue", "narration"):
        speaker = names.get(segment.character_id) or (
            "旁白" if segment.type == "narration" else "未知人物（待确认）"
        )
        mode = "vo" if segment.type == "narration" else {
            "spoken": "", "inner_monologue": "os", "voice_over": "vo", "unknown": "（发声方式待确认）",
        }[segment.delivery]
        # Structured delivery wins; explicit old labels are migrated on schema read.
        explicit = re.match(rf"^{re.escape(speaker)}(os|vo)?[：:]\s*", text, re.I)
        if explicit:
            text = text[explicit.end() :]
        return f"{speaker}{mode}：{text}"
    if segment.type == "inference_note":
        return text
    prefix = "△"
    return "\n".join(prefix + line.lstrip("△ ") for line in text.splitlines() if line.strip())


def format_screenplay(script, episode_no=1):
    names = {c.id: c.name for c in script.characters}
    scenes, notes, warnings = [], [], []
    for number, scene in enumerate(sorted(script.scenes, key=lambda s: (s.start_ms, s.index)), 1):
        heading, missing = scene_heading(scene.heading, episode_no, number)
        if missing:
            warnings.append(f"{episode_no}-{number}：{'、'.join(missing)}待确认；原场次：{scene.heading}")
        members = sorted(
            (s for s in script.segments if s.scene_id == scene.id),
            key=lambda s: (s.start_ms, s.end_ms),
        )
        cast, lines = [], []
        for segment in members:
            text = segment_line(segment, names)
            if not text:
                continue
            line = ScreenplayLine(segment_id=segment.id, text=text)
            if segment.type == "inference_note":
                notes.append(line)
                continue
            lines.append(line)
            present = []
            if segment.character_id in names:
                present.append(names[segment.character_id])
            elif segment.type in ("dialogue", "narration"):
                present.append("旁白" if segment.type == "narration" else "未知人物（待确认）")
            if segment.type == "action":
                present.extend(name for name in names.values() if name and name in segment.text)
            cast.extend(name for name in present if name not in cast)
        scenes.append(ScreenplayScene(scene_id=scene.id, heading=heading, cast=cast, lines=lines))
    title, ending = f"第{episode_no}集", f"——第{episode_no}集完——"
    paragraphs = [title]
    for scene in scenes:
        paragraphs.extend([scene.heading, "人物：" + ("、".join(scene.cast) or "未识别到明确人物")])
        paragraphs.extend(line.text for line in scene.lines)
    paragraphs.append(ending)
    text = "\n\n".join(paragraphs)
    if text.count("【闪回】") != text.count("【闪回结束】"):
        warnings.append("原始闪回标签未闭合，请人工复核；未新增闪回内容")
    return Screenplay(
        current_script_id=script.version_id,
        revision=script.revision,
        episode_no=episode_no,
        title=title,
        scenes=scenes,
        ending=ending,
        notes=notes,
        text=text,
        visible_chars=len(text.replace("\r", "").replace("\n", "")),
        all_chars=len(text),
        warnings=warnings,
    )
