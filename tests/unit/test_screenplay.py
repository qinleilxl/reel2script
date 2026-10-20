from pathlib import Path
from docx import Document
from app.schemas.script import Draft
from app.verification.engine import verify
from app.exporters.screenplay import format_screenplay, scene_heading
from app.exporters.documents import export_script


def screenplay_source():
    draft = Draft.model_validate_json(Path("tests/fixtures/omni.synthetic.json").read_text())
    draft.scenes[0].heading = "外景 城门 - 白天"
    script = verify(draft, [], [], [], 6000, "ep", "asset", "run", sampling_rate=0)
    action = script.segments[0].model_copy(
        update={
            "id": "action",
            "type": "action",
            "character_id": None,
            "text": "测试人物推开门。\n桌上放着信封。",
            "start_ms": 3000,
            "end_ms": 4000,
        }
    )
    narration = action.model_copy(update={"id": "narration", "type": "narration", "text": "门外传来脚步声。"})
    note = action.model_copy(update={"id": "note", "type": "inference_note", "text": "未证实的心理推断"})
    script.segments.extend([action, narration, note])
    return script


def test_scene_format_uses_only_explicit_scene_facts():
    assert scene_heading("外景 城门 - 白天", 7, 1) == ("7-1、日、外、城门", [])
    assert scene_heading("INT. 病房 - NIGHT", 7, 2) == ("7-2、夜、内、病房", [])
    assert scene_heading("1-3、晨、外、河岸", 7, 3) == ("7-3、晨、外、河岸", [])
    heading, missing = scene_heading("日光医院", 7, 4)
    assert heading == "7-4、时间待确认、内外待确认、日光医院"
    assert missing == ["昼夜", "内外景"]


def test_presentation_keeps_source_text_cast_and_inferences_separate():
    source = screenplay_source()
    original = source.model_dump()
    result = format_screenplay(source, 7)
    assert result.title == "第7集" and result.ending == "——第7集完——"
    assert "7-1、日、外、城门" in result.text
    assert "人物：测试人物、旁白" in result.text
    assert "测试人物：你竟然来了。" in result.text
    assert "△测试人物推开门。\n△桌上放着信封。" in result.text
    assert "旁白vo：门外传来脚步声。" in result.text
    assert "未证实的心理推断" not in result.text
    assert result.notes[0].text == "未证实的心理推断"
    assert result.visible_chars == len(result.text.replace("\n", ""))
    assert result.all_chars == len(result.text)
    assert source.model_dump() == original


def test_explicit_os_vo_and_flashback_labels_are_not_invented_or_duplicated():
    source = screenplay_source()
    source.segments[0].text = "测试人物os：有人来了。"
    legacy = source.segments[0].model_dump(exclude={"delivery"})
    source.segments[0] = type(source.segments[0]).model_validate(legacy)
    source.segments[1].text = "【闪回】"
    source.segments[2].type, source.segments[2].text = "action", "【闪回结束】"
    result = format_screenplay(source)
    assert "测试人物os：有人来了。" in result.text
    assert "测试人物：测试人物os" not in result.text
    assert "△【闪回】" not in result.text
    assert not result.warnings
    source.segments[2].text = "门被推开。"
    assert "闪回标签未闭合" in format_screenplay(source).warnings[0]


def test_docx_body_and_json_export_share_immutable_source(tmp_path):
    source = screenplay_source()
    path = tmp_path / "script.docx"
    export_script(source, path, "docx", episode_no=7)
    paragraphs = [p.text for p in Document(path).paragraphs]
    assert paragraphs[0] == "第7集"
    assert "7-1、日、外、城门" in paragraphs
    assert "△测试人物推开门。\n△桌上放着信封。" in paragraphs
    assert "测试人物：你竟然来了。" in paragraphs
    assert "旁白vo：门外传来脚步声。" in paragraphs
    assert paragraphs[-1] == "——第7集完——"
    assert "校验与溯源" not in paragraphs
    assert "未证实的心理推断" not in "\n".join(paragraphs)
    assert Document(path).core_properties.identifier.startswith("sha256:")
    assert "pBdr" not in Document(path).styles["Title"].element.xml
    assert "eastAsiaTheme" not in Document(path).styles["Title"].element.xml
    json_path = tmp_path / "script.json"
    export_script(source, json_path, "json", episode_no=7)
    assert json_path.read_text().find(source.version_id) >= 0


def test_legacy_projection_and_docx_exclude_overlay_and_effects_without_mutating_source(tmp_path):
    source = screenplay_source()
    source.segments.extend(
        [
            source.segments[0].model_copy(
                update={"id": "card", "type": "onscreen_text", "text": "画面文字：州衙正厅"}
            ),
            source.segments[0].model_copy(
                update={"id": "effect", "type": "action", "text": "测试人物瞪大眼睛，画面出现视觉扭曲特效。"}
            ),
        ]
    )
    original = source.model_dump()
    projected = format_screenplay(source)
    assert "△测试人物瞪大眼睛。" in projected.text
    assert "州衙正厅" not in projected.text and "特效" not in projected.text
    file = tmp_path / "clean.docx"
    export_script(source, file, "docx")
    body = "\n".join(p.text for p in Document(file).paragraphs)
    assert "州衙正厅" not in body and "特效" not in body and "校验与溯源" not in body
    assert source.model_dump() == original
