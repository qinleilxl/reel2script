"""Truth-set evaluator. No synthetic truth, no made-up performance claims.
Input manifest: [{id, truth_json, omni_json, verified_json, manual_seconds_a, manual_seconds_b}].
Each truth JSON must be manually labelled; predicted format is the v2.1 Script snapshot.
"""

import argparse
import json
import math
from pathlib import Path
from app.verification.alignment import normalize, distance


def percentile(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, math.ceil(len(values) * p) - 1)] if values else None


def metrics(truth, predicted):
    reference = [s for s in truth["segments"] if s["type"] == "dialogue"]
    hypothesis = [s for s in predicted["segments"] if s["type"] == "dialogue"]
    errors, characters, matched, timings, roles = 0, 0, 0, [], []
    used = set()
    for row in reference:
        possible = [
            (i, s)
            for i, s in enumerate(hypothesis)
            if i not in used and s["start_ms"] < row["end_ms"] and row["start_ms"] < s["end_ms"]
        ]
        best = min(
            possible,
            key=lambda item: distance(normalize(row["text"]), normalize(item[1]["text"])),
            default=None,
        )
        ref = normalize(row["text"])
        characters += len(ref)
        if best:
            i, s = best
            used.add(i)
            matched += 1
            errors += distance(ref, normalize(s["text"]))
            timings.extend([abs(s["start_ms"] - row["start_ms"]), abs(s["end_ms"] - row["end_ms"])])
            # Human identity labels must be stable canonical strings in the truth set.
            if row.get("character_name"):
                names = {c["id"]: c["name"] for c in predicted.get("characters", [])}
                roles.append(names.get(s.get("character_id")) == row["character_name"])
        else:
            errors += len(ref)
    errors += sum(len(normalize(s["text"])) for i, s in enumerate(hypothesis) if i not in used)
    return {
        "dialogue_cer": errors / characters if characters else None,
        "dialogue_coverage": matched / len(reference) if reference else None,
        "timing_p50_ms": percentile(timings, 0.5),
        "timing_p90_ms": percentile(timings, 0.9),
        "character_accuracy": sum(roles) / len(roles) if roles else None,
        "important_action_recall": None,
        "false_auto_pass_rate": None,
        "note": "关键动作与错误自动通过率需要逐项人工审计标签；不能由相似度自动冒充真值",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, default=Path("var/evaluation.json"))
    args = parser.parse_args()
    items = json.loads(args.manifest.read_text())
    results = []
    for item in items:
        truth = json.loads(Path(item["truth_json"]).read_text())
        if not truth.get("human_labelled"):
            raise SystemExit("Truth file must explicitly declare human_labelled=true")
        results.append(
            {
                "id": item["id"],
                "A_omni": metrics(truth, json.loads(Path(item["omni_json"]).read_text())),
                "B_auto_verify": metrics(truth, json.loads(Path(item["verified_json"]).read_text())),
                "review_time_saved_ratio": 1 - item["manual_seconds_b"] / item["manual_seconds_a"]
                if item.get("manual_seconds_a")
                else None,
            }
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(
            {"clips": len(items), "pilot_dataset_complete": 10 <= len(items) <= 20, "results": results},
            ensure_ascii=False,
            indent=2,
        )
    )
    print("Evaluation written; no claims are inferred for missing human labels:", args.output)
