// SSE protocol fixtures only. No production AI result is synthesized.
import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  useGenerationPreview,
  type GenerationSnapshot,
} from "./useGenerationPreview";
class Source extends EventTarget {
  static all: Source[] = [];
  onerror: (() => void) | null = null;
  closed = false;
  constructor(public url: string) {
    super();
    Source.all.push(this);
  }
  close() {
    this.closed = true;
  }
  send(data: GenerationSnapshot) {
    this.dispatchEvent(
      new MessageEvent("preview", { data: JSON.stringify(data) }),
    );
  }
}
afterEach(() => {
  vi.unstubAllGlobals();
  Source.all = [];
});
const snapshot = (state = "analyzing_omni"): GenerationSnapshot => ({
  job_id: "owned-job",
  state,
  stage: "analyzing_omni:0",
  terminal: state === "ready" || state === "failed",
  revision: 1,
  preview: {
    phase: "writing",
    characters: [],
    scenes: [],
    segments: [{ id: "s", text: "合成协议文字" }],
    timing_ready_ids: [],
  },
});
it("updates from real-shaped SSE deltas without issuing a generation request, and closes on completion", () => {
  vi.stubGlobal("EventSource", Source);
  const complete = vi.fn();
  const { result, unmount } = renderHook(() =>
    useGenerationPreview("owned-job", true, complete),
  );
  expect(Source.all).toHaveLength(1);
  act(() => Source.all[0].send(snapshot()));
  expect(result.current.snapshot?.preview?.segments[0].text).toBe(
    "合成协议文字",
  );
  act(() => Source.all[0].onerror?.());
  expect(result.current.connection).toBe("reconnecting");
  expect(Source.all).toHaveLength(1); // EventSource reconnects to the same read-only endpoint.
  act(() => Source.all[0].send(snapshot("ready")));
  expect(complete).toHaveBeenCalledTimes(1);
  expect(Source.all[0].closed).toBe(true);
  unmount();
});
it("reconnects for an explicit retry of the same job and ignores events for another job", () => {
  vi.stubGlobal("EventSource", Source);
  const { result, rerender, unmount } = renderHook(
    ({ running }) => useGenerationPreview("owned-job", running, vi.fn()),
    { initialProps: { running: false } },
  );
  act(() => Source.all[0].send({ ...snapshot(), job_id: "other" }));
  expect(result.current.snapshot).toBeNull();
  act(() => Source.all[0].send(snapshot("failed")));
  rerender({ running: true });
  expect(Source.all).toHaveLength(2);
  act(() => Source.all[1].send(snapshot()));
  expect(result.current.snapshot?.state).toBe("analyzing_omni");
  unmount();
  expect(Source.all[1].closed).toBe(true);
});
