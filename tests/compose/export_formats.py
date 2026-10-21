"""Container-only synthetic export runtime check, with no database or cloud writes."""

import json
import tempfile
from pathlib import Path
from zipfile import ZipFile
from docx import Document
from app.schemas.script import Draft
from app.verification.engine import verify
from app.exporters.documents import export_script

# This explicit fixture never participates in the application's Provider registry.
draft = Draft.model_validate(json.loads(__import__("sys").stdin.read()))
script = verify(
    draft, [], [], [], 6000, "synthetic-episode", "synthetic-asset", "synthetic-run", sampling_rate=0
)
expected = script.segments[0].text
with tempfile.TemporaryDirectory() as directory:
    paths = {kind: Path(directory) / ("synthetic." + kind) for kind in ["docx", "json", "txt", "srt"]}
    for kind, path in paths.items():
        export_script(script, path, kind)
        assert path.stat().st_size > 0
    assert json.loads(paths["json"].read_text())["segments"][0]["text"] == expected
    assert expected in paths["txt"].read_text()
    assert expected in "\n".join(p.text for p in Document(paths["docx"]).paragraphs)
    with ZipFile(paths["srt"]) as archive:
        assert expected in archive.read("第001集.srt").decode()
print("Four synthetic export formats parsed successfully; temporary files removed.")
