import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { GenerationPreview } from "./GenerationPreview";
import type { GenerationSnapshot } from "../hooks/useGenerationPreview";

afterEach(cleanup);
it("renders streaming OS, VO and overlapping actions using the screenplay format", () => {
  const snapshot: GenerationSnapshot = {
    job_id: "test-only",
    state: "analyzing_omni",
    stage: "analyzing_omni",
    terminal: false,
    revision: 1,
    preview: {
      phase: "writing",
      characters: [{ id: "c", name: "合成人物" }],
      scenes: [{ id: "s", heading: "内景 书房 日" }],
      timing_ready_ids: [],
      segments: [
        {
          id: "os",
          scene_id: "s",
          type: "dialogue",
          character_id: "c",
          delivery: "inner_monologue",
          text: "不能再等。",
        },
        {
          id: "vo",
          scene_id: "s",
          type: "dialogue",
          character_id: "c",
          delivery: "voice_over",
          text: "有人吗？",
        },
        {
          id: "action",
          scene_id: "s",
          type: "action",
          text: "合成人物放下茶杯。",
        },
        {
          id: "uncertain",
          scene_id: "s",
          type: "dialogue",
          character_id: "c",
          delivery: "unknown",
          text: "原文保留。",
        },
      ],
    },
  };
  render(
    <GenerationPreview
      snapshot={snapshot}
      connection="live"
      episodeNo={1}
      onSeek={() => {}}
    />,
  );
  expect(screen.getByText("合成人物os：不能再等。")).toBeTruthy();
  expect(screen.getByText("合成人物vo：有人吗？")).toBeTruthy();
  expect(screen.getByText("△合成人物放下茶杯。")).toBeTruthy();
  expect(
    screen.getByText("合成人物（发声方式待确认）：原文保留。"),
  ).toBeTruthy();
});
