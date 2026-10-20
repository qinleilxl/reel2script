import { describe, expect, it } from "vitest";
import type { Evidence } from "./types";
import {
  subtitleTextDifferences,
  applyCaptionSuggestion,
} from "./subtitle-text";

function cue(
  text: string,
  start = 1000,
  end = start + 500,
  id = `cue-${start}`,
): Evidence {
  return {
    id,
    kind: "subtitle",
    text,
    start_ms: start,
    end_ms: end,
    model: "synthetic-only",
    metadata: {
      source: "burned_in_ocr",
      subtitle_kind: "dialogue_subtitle",
      reliable: false,
    },
  };
}
const line = (text: string) => ({ type: "dialogue", text });
const names = () => [
  cue("学生陈铭前来报到"),
  cue("学生陈名前来报到", 1500),
  cue("学生陈铭前来报到", 2000),
];

describe("subtitle observations without automatic rewriting", () => {
  it("offers only the differing word while retaining punctuation and the rest of the turn", () => {
    const text = "学生陈明，前来报到。后面的台词不改。";
    const before = names();
    const original = JSON.stringify(before);
    const observations = subtitleTextDifferences(line(text), before);
    expect(observations).toHaveLength(1);
    expect(observations[0].variants[0]).toMatchObject({
      text: "学生陈铭前来报到",
      observations: 2,
    });
    expect(observations[0].suggestion?.text).toBe(
      "学生陈铭，前来报到。后面的台词不改。",
    );
    expect(JSON.stringify(before)).toBe(original);
    expect(text).toBe("学生陈明，前来报到。后面的台词不改。");
  });
  it("does not keep warning about a minority OCR variant after the word is corrected", () => {
    expect(
      subtitleTextDifferences(line("学生陈铭，前来报到。"), names()),
    ).toEqual([]);
  });
  it("inserts a missing caption character at the sentence boundary without changing the previous clause", () => {
    const text = "我们明天一起走到南门，门之约将至，我等不起。";
    const differences = subtitleTextDifferences(line(text), [
      cue("南门之约将至"),
    ]);
    expect(differences[0]?.suggestion?.text).toBe(
      "我们明天一起走到南门，南门之约将至，我等不起。",
    );
  });
  it("keeps final punctuation after an inserted word", () => {
    const differences = subtitleTextDifferences(line("各位大人慢走。"), [
      cue("各位大人慢走吧"),
    ]);
    expect(differences[0]?.suggestion?.text).toBe("各位大人慢走吧。");
  });
  it("shows an observation but no replacement when two locations are equally plausible", () => {
    const differences = subtitleTextDifferences(
      line("学生陈明前来报到。学生陈明前来报到。"),
      [cue("学生陈铭前来报到")],
    );
    expect(differences).toHaveLength(1);
    expect(differences[0].suggestion).toBeNull();
  });
  it("never copies a shared two-person caption into a single short turn", () => {
    expect(
      subtitleTextDifferences(line("你去哪了？"), [cue("你去哪了我去找他了")]),
    ).toEqual([]);
  });
  it("does not favor an overlapping duplicated observation over two independent time intervals", () => {
    const differences = subtitleTextDifferences(line("学生陈明前来报到。"), [
      cue("学生陈名前来报到", 1000, 1500, "a"),
      cue("学生陈名前来报到", 1000, 1500, "b"),
      cue("学生陈铭前来报到", 1500, 2500, "c"),
    ]);
    expect(differences[0]?.variants[0].text).toBe("学生陈铭前来报到");
  });
  it("does not suggest one of two equally supported variants", () => {
    const differences = subtitleTextDifferences(line("学生陈明前来报到。"), [
      cue("学生陈铭前来报到"),
      cue("学生陈名前来报到", 1500),
    ]);
    expect(differences).toHaveLength(1);
    expect(differences[0].suggestion).toBeNull();
    expect(
      subtitleTextDifferences(line("学生陈铭前来报到。"), [
        cue("学生陈铭前来报到"),
        cue("学生陈名前来报到", 1500),
      ]),
    ).toEqual([]);
  });
  it("ignores actions, overlays, audio transcripts, punctuation differences and unrelated OCR", () => {
    const text = "学生陈明，前来报到。";
    expect(subtitleTextDifferences({ type: "action", text }, names())).toEqual(
      [],
    );
    expect(
      subtitleTextDifferences(line(text), [cue("学生陈明前来报到")]),
    ).toEqual([]);
    expect(
      subtitleTextDifferences(line(text), [
        { ...cue("学生陈铭前来报到"), kind: "asr" },
      ]),
    ).toEqual([]);
    expect(
      subtitleTextDifferences(line(text), [
        {
          ...cue("学生陈铭前来报到"),
          metadata: { source: "burned_in_ocr", subtitle_kind: "overlay" },
        },
      ]),
    ).toEqual([]);
    expect(
      subtitleTextDifferences(line(text), [cue("全新剧情与此无关")]),
    ).toEqual([]);
  });
  it("retains Unicode offsets and other edits outside the caption", () => {
    const text = "😀学生陈明，前来报到。\n人工追加不删除。";
    const difference = subtitleTextDifferences(line(text), names())[0];
    expect(difference.suggestion?.text).toBe(
      "😀学生陈铭，前来报到。\n人工追加不删除。",
    );
    expect(applyCaptionSuggestion(text, difference.suggestion!)).toBe(
      difference.suggestion?.text,
    );
    expect(
      applyCaptionSuggestion(text + "刚输入的文字", difference.suggestion!),
    ).toBeNull();
  });
});
