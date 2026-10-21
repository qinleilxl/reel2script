from app.evaluation import metrics
import pytest


def row(text, start, end, **values):
    return dict(
        type="dialogue",
        text=text,
        start_ms=start,
        end_ms=end,
        character_name="虚构角色",
        delivery="spoken",
        **values,
    )


def test_many_to_many_grouping_keeps_text_and_roles_invariant():
    truth = {"human_labelled": True, "segments": [row("今天开始", 0, 1000), row("新的排练", 1000, 2000)]}
    candidate = {"segments": [row("今天", 0, 500), row("开始新的", 500, 1500), row("排练", 1500, 2000)]}
    result = metrics(truth, candidate)
    assert result["dialogue_cer"] == 0 and result["dialogue_coverage"] == 1
    assert result["character_accuracy"] == 1 and result["delivery_accuracy"] == 1
    assert result["aligned_groups"] == 1 and result["group_timing_p90_ms"] == 0


def test_hallucination_wrong_roles_delivery_and_missing_action_are_visible():
    truth = {
        "human_labelled": True,
        "annotations": {"actions": True},
        "segments": [
            row("开始排练", 0, 2000),
            {"type": "action", "text": "角色把书放在桌上", "start_ms": 0, "end_ms": 2000},
        ],
    }
    wrong = row("开始排练外加胡编", 0, 2000)
    wrong["character_name"] = "另一角色"
    wrong["delivery"] = "inner_monologue"
    result = metrics(truth, {"segments": [wrong]})
    assert (
        result["dialogue_cer"] > 0 and result["character_accuracy"] == 0 and result["delivery_accuracy"] == 0
    )
    assert result["actions"]["recall"] == 0
    assert metrics({"human_labelled": True, "segments": []}, {"segments": []})["actions"] is None
    with pytest.raises(ValueError):
        metrics({"segments": []}, {"segments": []})


def test_repeated_short_turns_are_not_dropped_and_nonoverlap_not_matched():
    truth = {"human_labelled": True, "segments": [row("好", 0, 100), row("好", 200, 300)]}
    result = metrics(truth, {"segments": [row("好", 0, 100)]})
    assert result["dialogue_coverage"] == 0.5 and result["dialogue_cer"] == 0.5
    assert metrics(truth, {"segments": [row("好好", 1000, 2000)]})["dialogue_coverage"] == 0
