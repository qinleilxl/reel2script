import pytest
from app.schemas.script import Script, Scene, Segment, Character
from app.pipelines.persistence import replace_range, regeneration_range
from app.errors import AppError


def current():
    return Script(
        episode_id="test",
        run_id="test-run",
        media_asset_id="test-media",
        duration_ms=10000,
        characters=[Character(id="c", name="测试人物")],
        scenes=[Scene(id="old-scene", index=1, start_ms=0, end_ms=10000, heading="日 外 城门")],
        segments=[
            Segment(
                id=name,
                scene_id="old-scene",
                type="dialogue",
                character_id="c",
                text=name,
                original_text=name,
                start_ms=start,
                end_ms=end,
                human_locked=True,
            )
            for name, start, end in [
                ("a", 1000, 4000),
                ("b", 3500, 5000),
                ("c", 4900, 6000),
                ("outside", 7000, 8000),
            ]
        ],
    )


def replacement():
    return Script(
        episode_id="test",
        run_id="new-run",
        media_asset_id="test-media",
        duration_ms=10000,
        characters=[Character(id="c", name="测试人物")],
        scenes=[Scene(id="new-scene", index=1, start_ms=1000, end_ms=6000, heading="日 外 城门")],
        segments=[
            Segment(
                id="new",
                scene_id="new-scene",
                type="dialogue",
                character_id="c",
                text="新结果",
                original_text="新结果",
                start_ms=1000,
                end_ms=6000,
            )
        ],
    )


def test_overlapping_turns_expand_before_confirmation_without_losing_outside_text():
    source = current()
    begin, end, rows = regeneration_range(source, 1000, 4000)
    assert (begin, end) == (1000, 6000) and [s.id for s in rows] == ["a", "b", "c"]
    with pytest.raises(AppError, match="REGENERATION_RANGE_CHANGED"):
        replace_range(source, replacement(), 1000, 4000)
    result = replace_range(source, replacement(), begin, end)
    assert [s.text for s in result.segments] == ["新结果", "outside"]
    untouched = next(s for s in result.segments if s.id == "outside")
    assert (untouched.start_ms, untouched.end_ms, untouched.character_id, untouched.original_text) == (
        7000,
        8000,
        "c",
        "outside",
    )
    # The source occurrence is partitioned only for chronology; its location facts are unchanged.
    assert [s.start_ms for s in result.scenes] == [0, 1000, 6000]
    assert next(s for s in result.scenes if s.id == untouched.scene_id).heading == "日 外 城门"
    assert source.segments[-1].scene_id == "old-scene"
    assert any(e.metadata.get("operation") == "range_scene_partition" for e in result.evidence)


def test_provider_result_outside_confirmed_range_never_publishes():
    output = replacement()
    output.segments[0].end_ms = 6100
    output.scenes[0].end_ms = 6100
    with pytest.raises(AppError, match="MODEL_TIMING_INVALID"):
        replace_range(current(), output, 1000, 6000)
