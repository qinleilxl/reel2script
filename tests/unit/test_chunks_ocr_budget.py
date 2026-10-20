from types import SimpleNamespace
from app.pipelines.normalize import chunks, merge_drafts
from app.providers.ocr import parse_srt, classify
from app.providers.secondary import budget_allows
from app.schemas.script import Draft
from pathlib import Path


def test_90_second_chunks_three_second_overlap():
    assert list(chunks(180000)) == [(0, 90000), (87000, 177000), (174000, 180000)]


def test_global_times_and_duplicates():
    d = Draft.model_validate_json(Path("tests/fixtures/omni.synthetic.json").read_text())
    result = merge_drafts([(d, 0), (d, 0)], 6000)
    assert len(result.segments) == 1
    assert merge_drafts([(d, 90000)], 96000).segments[0].start_ms == 91000


def test_subtitle_types_and_timestamp():
    cues = parse_srt(
        "1\n00:00:01,100 --> 00:00:03,200\n测试字幕\n\n2\n00:00:04,000 --> 00:00:05,000\nVIP 第1集\n"
    )
    assert (cues[0].start_ms, cues[0].end_ms) == (1100, 3200)
    assert cues[1].metadata["subtitle_kind"] == "overlay"
    assert classify("十年后") == "overlay"


def test_unknown_cost_or_budget_stops_secondary():
    assert not budget_allows([SimpleNamespace(estimated_cost=None)], 1, 20)
    assert not budget_allows([SimpleNamespace(estimated_cost=20)], 1, 20)
    assert not budget_allows([], None, 20)
    assert budget_allows([SimpleNamespace(estimated_cost=1)], 1, 20)
