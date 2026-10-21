"""Synthetic current-draft transport benchmark; no database, provider or cloud calls."""

import json
from pathlib import Path
from app.schemas.script import Draft, Evidence
from app.verification.engine import verify
from app.schemas.current import current_view, current_delta


def main():
    draft = Draft.model_validate_json(Path("tests/fixtures/omni.synthetic.json").read_text())
    draft.scenes = draft.scenes[:1]
    draft.scenes[0].start_ms = 0
    draft.scenes[0].end_ms = 100000
    original = draft.segments[0]
    draft.segments = [
        original.model_copy(
            update={
                "id": f"synthetic-{i}",
                "scene_id": draft.scenes[0].id,
                "start_ms": i * 1000,
                "end_ms": i * 1000 + 900,
            }
        )
        for i in range(100)
    ]
    script = verify(
        draft, [], [], [], 100000, "synthetic-episode", "synthetic-media", "synthetic-run", sampling_rate=0
    )
    script.version_id = "synthetic-current"
    script.revision = 1
    script.evidence.extend(
        Evidence(
            kind="subtitle",
            start_ms=i * 90,
            end_ms=i * 90 + 80,
            text="完全合成的字幕观察用于衡量传输体积",
            metadata={"source": "synthetic-benchmark"},
        )
        for i in range(1000)
    )
    before = current_view(script)
    script.segments[0].text = "仅修改这一条合成台词"
    script.revision = 2
    after = current_view(script)
    delta = current_delta(before, after)
    full_bytes = len(after.model_dump_json().encode())
    delta_bytes = len(delta.model_dump_json().encode())
    assert delta_bytes < full_bytes / 10
    report = {
        "synthetic": True,
        "segments": 100,
        "evidence": len(script.evidence),
        "full_response_bytes": full_bytes,
        "delta_response_bytes": delta_bytes,
        "reduction_ratio": 1 - delta_bytes / full_bytes,
        "note": "JSON transport/ledger response size only; current snapshot is still validated and stored in full. Not a real transcript or latency SLA.",
    }
    folder = Path("var/optimization-2026-10-21")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "save-benchmark.private.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
