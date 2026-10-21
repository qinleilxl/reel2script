"""Offline human-truth evaluation, invariant to subtitle-card / natural-turn grouping.

Connected overlap groups allow many:many matches. Group boundary errors do not
claim calibrated internal word times. Roles/delivery compare aligned characters.
"""

from collections import defaultdict
from difflib import SequenceMatcher
import math
from app.verification.alignment import normalize, distance

EVALUATION_VERSION = "human-overlap-groups-2.0"


def percentile(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, math.ceil(len(values) * p) - 1)] if values else None


def overlaps(a, b):
    return a["start_ms"] < b["end_ms"] and b["start_ms"] < a["end_ms"]


def dialogue_groups(left, right):
    parent = list(range(len(left) + len(right)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(left):
        for j, b in enumerate(right):
            if overlaps(a, b):
                parent[find(len(left) + j)] = find(i)
    groups = defaultdict(lambda: ([], []))
    for i, row in enumerate(left):
        groups[find(i)][0].append(row)
    for j, row in enumerate(right):
        groups[find(len(left) + j)][1].append(row)
    return groups.values()


def labelled_text(rows, names):
    text, tags = "", []
    for row in sorted(rows, key=lambda s: (s["start_ms"], s["end_ms"])):
        value = normalize(row["text"])
        text += value
        tags.extend(
            [(row, row.get("character_name") or names.get(row.get("character_id")), row.get("delivery"))]
            * len(value)
        )
    return text, tags


def metrics(truth, predicted):
    if truth.get("human_labelled") is not True:
        raise ValueError("Truth must explicitly declare human_labelled=true")
    for document in (truth, predicted):
        for row in document["segments"]:
            start, end = row["start_ms"], row["end_ms"]
            if (
                type(start) is not int
                or type(end) is not int
                or start < 0
                or end <= start
                or not isinstance(row["text"], str)
            ):
                raise ValueError(
                    "Evaluation segments require text and integer half-open millisecond intervals"
                )
    left = [s for s in truth["segments"] if s["type"] == "dialogue"]
    right = [s for s in predicted["segments"] if s["type"] == "dialogue"]
    tn = {c["id"]: c["name"] for c in truth.get("characters", [])}
    pn = {c["id"]: c["name"] for c in predicted.get("characters", [])}
    errors = characters = matched_chars = role_correct = role_total = delivery_correct = delivery_total = 0
    covered = set()
    timings = []
    groups = 0
    for refs, hyps in dialogue_groups(left, right):
        reference, rtags = labelled_text(refs, tn)
        hypothesis, htags = labelled_text(hyps, pn)
        if len(reference) * len(hypothesis) > 25_000_000:
            raise ValueError("Overlapping evaluation group too large; split the human manifest into clips")
        characters += len(reference)
        errors += distance(reference, hypothesis)
        group_matches = 0
        for block in SequenceMatcher(None, reference, hypothesis, autojunk=False).get_matching_blocks():
            for k in range(block.size):
                row, name, delivery = rtags[block.a + k]
                other, pname, pdelivery = htags[block.b + k]
                if not overlaps(row, other):
                    continue
                matched_chars += 1
                group_matches += 1
                covered.add(id(row))
                if name and "未知" not in name:
                    role_total += 1
                    role_correct += name == pname
                if delivery and delivery != "unknown":
                    delivery_total += 1
                    delivery_correct += delivery == pdelivery
        if refs and hyps and group_matches:
            groups += 1
            timings.extend(
                [
                    abs(min(s["start_ms"] for s in refs) - min(s["start_ms"] for s in hyps)),
                    abs(max(s["end_ms"] for s in refs) - max(s["end_ms"] for s in hyps)),
                ]
            )
    actions = None
    if truth.get("annotations", {}).get("actions"):
        reference = [s for s in truth["segments"] if s["type"] == "action"]
        hypothesis = [s for s in predicted["segments"] if s["type"] == "action"]
        candidates = sorted(
            [
                (
                    1
                    - distance(normalize(a["text"]), normalize(b["text"]))
                    / max(len(normalize(a["text"])), len(normalize(b["text"])), 1),
                    i,
                    j,
                )
                for i, a in enumerate(reference)
                for j, b in enumerate(hypothesis)
                if overlaps(a, b)
            ],
            reverse=True,
        )
        used_a, used_b = set(), set()
        for score, i, j in candidates:
            if score >= 0.75 and i not in used_a and j not in used_b:
                used_a.add(i)
                used_b.add(j)
        actions = {
            "precision": len(used_b) / len(hypothesis) if hypothesis else None,
            "recall": len(used_a) / len(reference) if reference else None,
            "matched": len(used_a),
            "truth": len(reference),
            "predicted": len(hypothesis),
        }
    return {
        "evaluation_version": EVALUATION_VERSION,
        "dialogue_cer": errors / characters if characters else None,
        "dialogue_coverage": len(covered) / len(left) if left else None,
        "dialogue_character_coverage": matched_chars / characters if characters else None,
        "character_accuracy": role_correct / role_total if role_total else None,
        "delivery_accuracy": delivery_correct / delivery_total if delivery_total else None,
        "aligned_groups": groups,
        "group_timing_p50_ms": percentile(timings, 0.5),
        "group_timing_p90_ms": percentile(timings, 0.9),
        "actions": actions,
        "note": "人工真值；多对多时间重叠组；角色/发声按匹配字符加权；组端点误差不表示内部字级时间准确率。",
    }
