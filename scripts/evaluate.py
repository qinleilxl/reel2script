"""Evaluate human-labelled clips and named candidates without model/network calls.
Manifest: [{id, truth_json, candidates: {baseline: file, revised: file}, manual_seconds: {...}}].
"""

import argparse
import json
import math
from pathlib import Path
from app.evaluation import metrics


def evaluate_manifest(manifest):
    results = []
    for item in manifest:
        truth = json.loads(Path(item["truth_json"]).read_text())
        candidates = item.get("candidates")
        if not candidates:
            # Backward-compatible input, without suggesting AutoVerify is active.
            candidates = {"baseline": item["omni_json"]}
            if item.get("verified_json"):
                candidates["legacy_comparison"] = item["verified_json"]
        scores = {
            name: metrics(truth, json.loads(Path(file).read_text())) for name, file in candidates.items()
        }
        seconds = item.get("manual_seconds", {})
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
            for value in seconds.values()
        ):
            raise ValueError("Manual durations must be positive observed seconds")
        results.append({"id": item["id"], "candidates": scores, "manual_seconds": seconds})
    return {
        "clips": len(results),
        "human_dataset_supplied": bool(results),
        "results": results,
        "note": "Dataset size alone does not certify accuracy or representativeness.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path, default=Path("var/evaluation.json"))
    args = parser.parse_args()
    result = evaluate_manifest(json.loads(args.manifest.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print("Evaluation written; missing human labels never imply success.")


if __name__ == "__main__":
    main()
