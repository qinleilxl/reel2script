import json
import hashlib
from zipfile import ZipFile, ZIP_DEFLATED
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Cm
from docx.shared import RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from app.exporters.screenplay import format_screenplay
from app.schemas.current import current_view


def timecode(ms):
    return f"{ms // 60000:02}:{ms // 1000 % 60:02}.{ms % 1000:03}"


def export_script(script, path, format, episode_no=1):
    return export_book([(episode_no, script)], path, format)


def srt_text(script):
    def stamp(ms):
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"

    lines = sorted((s for s in script.segments if s.type == "dialogue"), key=lambda s: (s.start_ms, s.end_ms))
    markers = {"spoken": "", "inner_monologue": "（内心OS）", "voice_over": "（画外音VO）", "unknown": "（发声方式待确认）"}
    content = "\n\n".join(
        f"{i}\n{stamp(s.start_ms)} --> {stamp(s.end_ms)}\n{markers[s.delivery]}{s.text}"
        for i, s in enumerate(lines, 1)
    )
    return content + ("\n" if content else "")


def preview_book(entries, format, title=None):
    if format == "json":
        payload = (
            {
                "title": title,
                "episodes": [
                    {"episode_no": n, "script": current_view(item).model_dump()} for n, item in entries
                ],
            }
            if title
            else current_view(entries[0][1]).model_dump()
        )
        return json.dumps(payload, ensure_ascii=False, indent=2)
    if format == "srt":
        return "\n\n".join(f"第{n:03}集.srt\n\n{srt_text(script)}" for n, script in entries)
    return "\n\n".join(format_screenplay(item, n).text for n, item in entries)


def exportable_count(entries, format):
    if format == "json":
        return sum(len(script.segments) for _, script in entries)
    if format == "srt":
        return sum(s.type == "dialogue" for _, script in entries for s in script.segments)
    return sum(
        len(scene.lines) for number, script in entries for scene in format_screenplay(script, number).scenes
    )


def export_book(entries, path, format, title=None):
    script = entries[0][1]
    if format == "json":
        path.write_text(preview_book(entries, format, title), encoding="utf-8")
        return
    if format == "txt":
        path.write_text(preview_book(entries, format, title), encoding="utf-8")
        return
    if format == "srt":
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
            for number, item in entries:
                archive.writestr(f"第{number:03}集.srt", srt_text(item))
        return
    if format != "docx":
        raise ValueError("unsupported export format")
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin = section.bottom_margin = Cm(2.3)
    section.left_margin = section.right_margin = Cm(2.5)
    style = doc.styles["Normal"]
    style.font.name = "Arial"
    style.font.size = Pt(11)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "Songti SC")
    language = OxmlElement("w:lang")
    language.set(qn("w:val"), "zh-CN")
    language.set(qn("w:eastAsia"), "zh-CN")
    style.element.rPr.append(language)
    wrap = OxmlElement("w:wordWrap")
    wrap.set(qn("w:val"), "1")
    style.element.get_or_add_pPr().append(wrap)
    style.paragraph_format.line_spacing = 1.5
    style.paragraph_format.space_after = Pt(8)
    for name, size in [("Title", 18), ("Heading 1", 13), ("Heading 2", 12)]:
        heading = doc.styles[name]
        heading.font.name = "Arial"
        heading.font.size = Pt(size)
        heading.font.color.rgb = RGBColor(0, 0, 0)
        fonts = heading.element.get_or_add_rPr().rFonts
        fonts.set(qn("w:eastAsia"), "Songti SC")
        for attribute in ("asciiTheme", "eastAsiaTheme", "hAnsiTheme", "cstheme"):
            fonts.attrib.pop(qn("w:" + attribute), None)
        for border in list(heading.element.iter(qn("w:pBdr"))):
            border.getparent().remove(border)
    for index, (episode_no, script) in enumerate(entries):
        if index:
            doc.add_page_break()
        screenplay = format_screenplay(script, episode_no)
        heading = doc.add_paragraph(screenplay.title, "Title")
        heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for scene in screenplay.scenes:
            doc.add_heading(scene.heading, 1)
            cast = doc.add_paragraph("人物：" + ("、".join(scene.cast) or "未识别到明确人物"))
            cast.paragraph_format.keep_with_next = True
            for line in scene.lines:
                doc.add_paragraph(line.text)
        doc.add_paragraph(screenplay.ending).alignment = WD_ALIGN_PARAGRAPH.CENTER
    # Provenance and historical review metadata are retained in the JSON snapshot,
    # not injected into a screenplay intended for production.
    manifest = json.dumps([(n, item.model_dump()) for n, item in entries], sort_keys=True, ensure_ascii=False)
    doc.core_properties.identifier = "sha256:" + hashlib.sha256(manifest.encode()).hexdigest()
    if title:
        doc.core_properties.title = title
    footer = section.footer.paragraphs[0]
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    doc.save(str(path))
