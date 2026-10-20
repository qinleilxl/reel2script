"""Synthetic regression cases: no fixture is used by the production Provider."""

from pathlib import Path
from types import SimpleNamespace
import json
import pytest
from app.schemas.script import Draft, Evidence
from app.pipelines.subtitles import map_subtitles
from app.pipelines.normalize import merge_drafts
from app.pipelines.preview import PreviewWriter


def source():
    draft = Draft.model_validate_json(Path("tests/fixtures/omni.synthetic.json").read_text())
    draft.characters.append(draft.characters[0].model_copy(update={"id": "c2", "name": "另一个测试人物"}))
    first = draft.segments[0]
    first.text, first.start_ms, first.end_ms = "你去哪了？", 1000, 2000
    second = first.model_copy(
        update={"id": "s2", "character_id": "c2", "text": "我去找他了。", "start_ms": 2000, "end_ms": 3000}
    )
    draft.segments.append(second)
    return draft


@pytest.mark.parametrize("kind", ["subtitle_track", "burned_in_ocr"])
def test_shared_caption_does_not_copy_other_speakers_words_or_expand_turn_times(kind):
    draft = source()
    cue = Evidence(
        kind="subtitle",
        start_ms=1000,
        end_ms=3000,
        text="你去哪了？我去找他了。",
        metadata={"subtitle_kind": "dialogue_subtitle", "source": kind, "reliable": kind == "subtitle_track"},
    )
    before = draft.model_dump()
    script = map_subtitles(draft, [cue], 6000, "ep", "asset", "run")
    assert [s.text for s in script.segments] == [s.text for s in draft.segments]
    assert [(s.start_ms, s.end_ms) for s in script.segments] == [(1000, 2000), (2000, 3000)]
    assert all(cue.id in s.evidence_ids for s in script.segments)
    assert script.verification_summary["subtitle_anchored_segment_ids"] == []
    assert draft.model_dump() == before


def test_uncertain_identity_is_unknown_but_original_claim_and_evidence_are_retained():
    draft = source()
    draft.segments[0].speaker_uncertain = True
    draft.segments[0].speaker_evidence = ["turn_change"]
    script = map_subtitles(draft, [], 6000, "ep", "asset", "run")
    row = script.segments[0]
    assert row.character_id is None and row.verification.requires_human_review
    assert row.verification.status == "unverified" and not script.review_issues
    evidence = next(e for e in script.evidence if e.id == row.evidence_ids[0])
    assert evidence.metadata["character_id"] == draft.segments[0].character_id
    assert evidence.metadata["speaker_evidence"] == ["turn_change"]
    assert evidence.metadata["calibrated"] is False


def test_repeated_words_inside_one_chunk_are_not_deduplicated():
    draft = source()
    draft.segments[1] = draft.segments[0].model_copy(update={"id": "repeated"})
    assert len(merge_drafts([(draft, 0)], 6000).segments) == 2
    draft.segments[1].character_id = None
    assert len(merge_drafts([(draft, 0)], 6000).segments) == 2


def test_preview_throttles_parsing_and_final_draft_flushes_all_text(monkeypatch):
    import app.pipelines.preview as module

    real_parse = module.partial_draft
    parsed = []
    now = [0.0]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(module, "partial_draft", lambda text: (parsed.append(text), real_parse(text))[1])
    writer = PreviewWriter(None, {})
    writer.save = lambda **_: None
    content = json.dumps(source().model_dump(), ensure_ascii=False)
    for i in range(1, 101):
        now[0] = i / 1000
        writer.delta(content[:i], 0, 0)
    assert len(parsed) == 1
    now[0] = 0.5
    writer.delta(content, 0, 0)
    assert len(parsed) == 2 and len(writer.payload["segments"]) == 2
    writer.delta(content, 1, 6000)
    assert len(parsed) == 3
    writer.draft(source())
    assert writer.payload["segments"] == source().model_dump()["segments"]


def test_ocr_decodes_once_reuses_sampled_frames_and_keeps_every_interval(monkeypatch, tmp_path):
    import app.providers.ocr as module
    from app.config import Settings

    decodes, reads = [], []

    def decode(config, inputs, outputs, timeout):
        decodes.append(outputs)
        pattern = Path(outputs[-1])
        for n in range(12):
            (pattern.parent / f"{n:06d}.png").touch()

    def read(path, provider, cropped=False):
        assert cropped
        reads.append(path.name)
        return f"合成字幕{int(path.stem) // 2}", 95

    monkeypatch.setattr(module, "ffmpeg", decode)
    monkeypatch.setattr(module, "read_frame", read)
    result = module.subtitle_evidence(
        SimpleNamespace(download=lambda *_: None),
        {"playback_key": "synthetic", "duration_ms": 6000},
        Settings(_env_file=None, work_dir=str(tmp_path)),
        lambda: None,
    )
    assert len(decodes) == 1 and len(reads) == len(set(reads)) == 12
    assert [(c["start_ms"], c["end_ms"]) for c in result["data"]] == [
        (n, n + 1000) for n in range(0, 6000, 1000)
    ]
    assert all(c["metadata"]["reliable"] is False for c in result["data"])


def test_uncertain_speaker_is_not_shown_as_confirmed_in_streaming_preview():
    draft = source()
    draft.segments[0].speaker_uncertain = True
    writer = PreviewWriter(None, {})
    writer.save = lambda **_: None
    writer.delta(draft.model_dump_json(), 0, 0)
    assert writer.payload["segments"][0]["character_id"] is None
    assert writer.payload["segments"][1]["character_id"] == "part-0:c2"

    writer.draft(draft)
    assert writer.payload["segments"][0]["character_id"] is None
    assert draft.segments[0].character_id is not None
