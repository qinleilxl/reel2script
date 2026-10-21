import { describe, expect, it } from "vitest";
import { applyScriptDelta, type ScriptDelta } from "./current-draft";
import type { Script } from "./types";
const base = {
  id: "draft",
  episode_id: "ep",
  revision: 4,
  characters: [],
  scenes: [],
  segments: [
    { id: "a", text: "before" },
    { id: "b", text: "keep" },
  ],
  evidence: [],
  review_issues: [],
  warnings: [],
  verification_summary: {},
} as unknown as Script;
const delta = {
  kind: "script_delta",
  id: "draft",
  episode_id: "ep",
  base_revision: 4,
  revision: 5,
  changes: { segments: [{ id: "a", text: "after" }] },
  removed: {},
} as ScriptDelta;
describe("current draft delta", () => {
  it("updates only changed records and preserves original data", () => {
    const next = applyScriptDelta(base, delta);
    expect(next.segments.map((s) => s.text)).toEqual(["after", "keep"]);
    expect(base.segments[0].text).toBe("before");
    expect(next.evidence).toBe(base.evidence);
    expect(applyScriptDelta(next, delta)).toBe(next);
  });
  it("rejects stale or unrelated revisions", () => {
    expect(() => applyScriptDelta({ ...base, revision: 3 }, delta)).toThrow(
      /其他窗口/,
    );
    expect(() => applyScriptDelta({ ...base, id: "other" }, delta)).toThrow(
      /已变化/,
    );
  });
});
