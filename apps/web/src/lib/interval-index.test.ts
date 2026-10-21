import { describe, it, expect } from "vitest";
import { intervalIndex } from "./interval-index";
import { activeAt } from "../hooks/useScriptSync";
describe("overlap interval index", () => {
  it("matches a full scan for unsorted, nested, overlapping intervals and boundaries", () => {
    const rows = Array.from({ length: 1000 }, (_, i) => ({
      id: String(i),
      start_ms: (i * 137) % 90000,
      end_ms: ((i * 137) % 90000) + (i % 31) * 150 + 1,
    })).reverse();
    const query = intervalIndex(rows);
    for (let ms = 0; ms < 95000; ms += 83)
      expect(query(ms)).toEqual(activeAt(rows, ms));
    expect(intervalIndex([])(0)).toEqual([]);
  });
});
