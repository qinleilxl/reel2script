import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { SegmentEditor } from "./SegmentEditor";
import { api } from "../lib/api/client";
import type { Script } from "../lib/types";
vi.mock("../lib/api/client", () => ({ api: vi.fn() }));
function source(): Script {
  return {
    id: "synthetic-current",
    revision: 1,
    episode_id: "synthetic-episode",
    workflow_mode: "subtitle_timeline",
    duration_ms: 6000,
    media_asset_id: "test-media",
    run_id: "test-run",
    characters: [{ id: "c", name: "合成人物", aliases: [], description: "" }],
    scenes: [
      {
        id: "scene",
        index: 1,
        start_ms: 0,
        end_ms: 6000,
        heading: "UNKNOWN",
        summary: "",
      },
    ],
    segments: [
      {
        id: "segment",
        scene_id: "scene",
        type: "dialogue",
        character_id: "c",
        delivery: "spoken",
        text: "合成测试文字",
        original_text: "合成测试文字",
        start_ms: 1000,
        end_ms: 3000,
        timing_quality: "estimated",
        evidence_ids: [],
        verification: {
          status: "unverified",
          reasons: [],
          automatic_resolution: null,
          requires_human_review: false,
          last_verified_run_id: null,
        },
      },
    ],
    evidence: [],
    review_issues: [],
    verification_summary: {},
    warnings: [],
  };
}
const state = vi.fn(),
  changed = vi.fn();
let flush: { current: (() => Promise<boolean>) | null };
function result(text: string, revision = 2): Script {
  const current = source();
  current.revision = revision;
  current.segments[0].text = text;
  return current;
}
function Harness({ initial }: { initial?: Script }) {
  const [script, setScript] = useState(() => initial ?? source());
  return (
    <SegmentEditor
      script={script}
      segment={script.segments[0]}
      roles={[]}
      clock={2000}
      onChanged={(next, before) => {
        changed(next, before);
        setScript(next);
      }}
      onSeek={() => {}}
      onPrevious={() => {}}
      onNext={() => {}}
      onDelete={() => {}}
      onRegenerate={() => {}}
      onSaveState={state}
      saveActionRef={flush}
    />
  );
}
beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  flush = { current: null };
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});
async function tick(ms = 1001) {
  await act(async () => {
    vi.advanceTimersByTime(ms);
    await Promise.resolve();
  });
}
describe("current-draft autosave", () => {
  it("shows subtitle differences without writing, and adopts only the selected word on an explicit click", async () => {
    const initial = source();
    const paragraph = "学生陈明，前来报到。\n人工追加内容保留。";
    initial.segments[0].text = paragraph;
    initial.segments[0].original_text = paragraph;
    initial.segments[0].delivery = "inner_monologue";
    initial.evidence = [
      "学生陈铭前来报到",
      "学生陈名前来报到",
      "学生陈铭前来报到",
    ].map((text, i) => ({
      id: `caption-${i}`,
      kind: "subtitle",
      model: "synthetic-only",
      text,
      start_ms: 1000 + i * 500,
      end_ms: 1500 + i * 500,
      metadata: {
        source: "burned_in_ocr",
        subtitle_kind: "dialogue_subtitle",
        reliable: false,
      },
    }));
    initial.segments[0].evidence_ids = initial.evidence.map((e) => e.id);
    const saved = structuredClone(initial);
    saved.revision = 2;
    saved.segments[0].text = "学生陈铭，前来报到。\n人工追加内容保留。";
    vi.mocked(api).mockResolvedValue(saved);
    render(<Harness initial={initial} />);
    expect(screen.getByRole("region", { name: "字幕用字对照" })).toBeTruthy();
    await tick(3000);
    expect(api).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "只替换差异文字" }));
    expect(
      (screen.getByLabelText("当前工作文字") as HTMLTextAreaElement).value,
    ).toBe(saved.segments[0].text);
    await tick();
    expect(vi.mocked(api).mock.calls[0][1]?.body).toMatchObject({
      expected_revision: 1,
      text: saved.segments[0].text,
      delivery: "inner_monologue",
      character_id: "c",
      confirm: false,
    });
    expect(screen.queryByRole("region", { name: "字幕用字对照" })).toBeNull();
    expect(initial.segments[0].text).toBe(paragraph);
  });
  it("does not offer a replacement for a caption with ambiguous repeated locations", () => {
    const initial = source();
    initial.segments[0].text = "学生陈明前来报到。学生陈明前来报到。";
    initial.evidence = [
      {
        id: "caption",
        kind: "subtitle",
        model: "synthetic-only",
        text: "学生陈铭前来报到",
        start_ms: 1000,
        end_ms: 1500,
        metadata: {
          source: "burned_in_ocr",
          subtitle_kind: "dialogue_subtitle",
        },
      },
    ];
    initial.segments[0].evidence_ids = ["caption"];
    render(<Harness initial={initial} />);
    expect(screen.getByRole("region", { name: "字幕用字对照" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "只替换差异文字" })).toBeNull();
    expect(api).not.toHaveBeenCalled();
  });
  it("saves delivery separately from role and dialogue text", async () => {
    const saved = result("合成测试文字");
    saved.segments[0].delivery = "inner_monologue";
    vi.mocked(api).mockResolvedValue(saved);
    render(<Harness />);
    fireEvent.change(screen.getByLabelText("发声方式"), {
      target: { value: "inner_monologue" },
    });
    await tick();
    expect(vi.mocked(api).mock.calls[0][1]?.body).toMatchObject({
      delivery: "inner_monologue",
      character_id: "c",
      text: "合成测试文字",
      expected_revision: 1,
    });
    expect((screen.getByLabelText("发声方式") as HTMLSelectElement).value).toBe(
      "inner_monologue",
    );
    await tick(3000);
    expect(api).toHaveBeenCalledTimes(1);
  });
  it("keeps a delivery change that arrives during an earlier text save", async () => {
    let resolve!: (v: Script) => void;
    const saved = result("合成新文字", 3);
    saved.segments[0].delivery = "inner_monologue";
    vi.mocked(api)
      .mockImplementationOnce(
        () =>
          new Promise((r) => {
            resolve = r;
          }),
      )
      .mockResolvedValueOnce(saved);
    render(<Harness />);
    fireEvent.change(screen.getByLabelText("当前工作文字"), {
      target: { value: "合成新文字" },
    });
    await tick();
    fireEvent.change(screen.getByLabelText("发声方式"), {
      target: { value: "inner_monologue" },
    });
    await act(async () => {
      resolve(result("合成新文字"));
      await Promise.resolve();
    });
    await tick();
    expect(vi.mocked(api).mock.calls[1][1]?.body).toMatchObject({
      delivery: "inner_monologue",
      expected_revision: 2,
    });
  });
  it("splits one person's OS and spoken lines with independent delivery", async () => {
    vi.mocked(api).mockResolvedValue(source());
    render(<Harness />);
    const textarea = screen.getByLabelText(
      "当前工作文字",
    ) as HTMLTextAreaElement;
    textarea.setSelectionRange(2, 2);
    fireEvent.select(textarea);
    fireEvent.click(screen.getByRole("button", { name: /^拆分$/ }));
    fireEvent.change(screen.getByLabelText("前半句发声方式"), {
      target: { value: "inner_monologue" },
    });
    fireEvent.change(screen.getByLabelText("后半句发声方式"), {
      target: { value: "spoken" },
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "保存为两段对白" }));
      await Promise.resolve();
    });
    expect(vi.mocked(api).mock.calls[0][1]?.body).toMatchObject({
      split_at: 2,
      boundary_ms: 2000,
      second_character_id: "c",
      first_delivery: "inner_monologue",
      second_delivery: "spoken",
    });
  });
  it("adds an observed action with its own overlapping time range", async () => {
    vi.mocked(api).mockResolvedValue(source());
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "补充动作" }));
    fireEvent.change(screen.getByLabelText("补充动作内容"), {
      target: { value: "合成人物放下茶杯。" },
    });
    fireEvent.change(screen.getByLabelText("动作开始（毫秒）"), {
      target: { value: "1500" },
    });
    fireEvent.change(screen.getByLabelText("动作结束（毫秒）"), {
      target: { value: "2500" },
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "保存动作" }));
      await Promise.resolve();
    });
    expect(vi.mocked(api).mock.calls[0]).toEqual([
      "/episodes/synthetic-episode/actions",
      {
        method: "POST",
        body: {
          expected_revision: 1,
          scene_id: "scene",
          text: "合成人物放下茶杯。",
          start_ms: 1500,
          end_ms: 2500,
        },
      },
    ]);
  });
  it("keeps an unsaved action when switching entries and allows explicit cancellation", async () => {
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "补充动作" }));
    fireEvent.change(screen.getByLabelText("补充动作内容"), {
      target: { value: "尚未保存的观察" },
    });
    let allowed = true;
    await act(async () => {
      allowed = await flush.current!();
    });
    expect(allowed).toBe(false);
    expect(
      (screen.getByLabelText("补充动作内容") as HTMLTextAreaElement).value,
    ).toBe("尚未保存的观察");
    fireEvent.click(screen.getByRole("button", { name: "取消补充" }));
    await act(async () => {
      allowed = await flush.current!();
    });
    expect(allowed).toBe(true);
    expect(api).not.toHaveBeenCalled();
  });
  it("waits for Chinese composition to finish and saves once", async () => {
    vi.mocked(api).mockResolvedValue(result("中文输入完成"));
    render(<Harness />);
    const text = screen.getByLabelText("当前工作文字");
    fireEvent.compositionStart(text);
    fireEvent.change(text, { target: { value: "中文输入完成" } });
    await tick(2000);
    expect(api).not.toHaveBeenCalled();
    fireEvent.compositionEnd(text);
    await tick();
    expect(api).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api).mock.calls[0][1]?.body).toMatchObject({
      text: "中文输入完成",
      expected_revision: 1,
    });
    await tick(3000);
    expect(api).toHaveBeenCalledTimes(1);
    expect(state).toHaveBeenLastCalledWith("saved");
  });
  it("retains typing that arrives while a save is in flight, then saves against the new revision", async () => {
    let resolve!: (v: Script) => void;
    vi.mocked(api)
      .mockImplementationOnce(
        () =>
          new Promise((r) => {
            resolve = r;
          }),
      )
      .mockResolvedValueOnce(result("后续文字", 3));
    render(<Harness />);
    const text = screen.getByLabelText("当前工作文字");
    fireEvent.change(text, { target: { value: "先提交文字" } });
    await tick();
    expect(api).toHaveBeenCalledTimes(1);
    fireEvent.change(text, { target: { value: "后续文字" } });
    await tick();
    expect(api).toHaveBeenCalledTimes(1);
    await act(async () => {
      resolve(result("先提交文字"));
      await Promise.resolve();
    });
    expect((text as HTMLTextAreaElement).value).toBe("后续文字");
    await tick();
    expect(api).toHaveBeenCalledTimes(2);
    expect(vi.mocked(api).mock.calls[1][1]?.body).toMatchObject({
      text: "后续文字",
      expected_revision: 2,
    });
    await tick(3000);
    expect(api).toHaveBeenCalledTimes(2);
  });
  it("keeps input after a conflict and does not retry automatically", async () => {
    vi.mocked(api).mockRejectedValue(new Error("其他窗口已修改"));
    render(<Harness />);
    const text = screen.getByLabelText("当前工作文字");
    fireEvent.change(text, { target: { value: "不能丢失的人工输入" } });
    await tick();
    expect(screen.getByRole("alert").textContent).toContain("其他窗口已修改");
    expect((text as HTMLTextAreaElement).value).toBe("不能丢失的人工输入");
    await tick(10000);
    expect(api).toHaveBeenCalledTimes(1);
    expect(state).toHaveBeenLastCalledWith("error");
  });
  it("does not send incomplete time ranges", async () => {
    render(<Harness />);
    fireEvent.change(screen.getByLabelText("开始（毫秒）"), {
      target: { value: "4000" },
    });
    await tick(2000);
    expect(api).not.toHaveBeenCalled();
    expect(state).toHaveBeenLastCalledWith("invalid");
  });
  it("awaits the pending save before navigation without sending it twice", async () => {
    let resolve!: (v: Script) => void;
    vi.mocked(api).mockImplementationOnce(
      () =>
        new Promise((r) => {
          resolve = r;
        }),
    );
    render(<Harness />);
    fireEvent.change(screen.getByLabelText("当前工作文字"), {
      target: { value: "等待保存完成" },
    });
    await tick();
    const waiting = flush.current!();
    let saved = false;
    await act(async () => {
      resolve(result("等待保存完成"));
      saved = await waiting;
      await Promise.resolve();
    });
    expect(saved).toBe(true);
    expect(api).toHaveBeenCalledTimes(1);
  });
});

it("reuses the same save key after an uncertain network result", async () => {
  vi.mocked(api)
    .mockRejectedValueOnce(new Error("网络连接中断"))
    .mockResolvedValueOnce(result("需要保留的编辑"));
  render(<Harness />);
  fireEvent.change(screen.getByLabelText("当前工作文字"), {
    target: { value: "需要保留的编辑" },
  });
  await tick();
  expect(api).toHaveBeenCalledTimes(1);
  await act(async () => {
    await flush.current!();
  });
  expect(api).toHaveBeenCalledTimes(2);
  expect(vi.mocked(api).mock.calls[0][1]?.key).toBe(
    vi.mocked(api).mock.calls[1][1]?.key,
  );
  expect(changed).toHaveBeenCalled();
});

it("merges an actual delta while preserving unrelated scenes and observations", async () => {
  const initial = source();
  vi.mocked(api).mockResolvedValueOnce({
    kind: "script_delta",
    id: initial.id,
    episode_id: initial.episode_id,
    base_revision: 1,
    revision: 2,
    changes: { segments: [{ ...initial.segments[0], text: "增量后的正文" }] },
    removed: {},
  });
  render(<Harness initial={initial} />);
  fireEvent.change(screen.getByLabelText("当前工作文字"), {
    target: { value: "增量后的正文" },
  });
  await tick();
  const updated = changed.mock.calls[0][0] as Script;
  expect(updated.revision).toBe(2);
  expect(updated.scenes).toEqual(initial.scenes);
  expect(updated.evidence).toEqual(initial.evidence);
  expect((screen.getByLabelText("当前工作文字") as HTMLTextAreaElement).value).toBe("增量后的正文");
});
