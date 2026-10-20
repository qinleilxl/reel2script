import { describe, expect, it, vi } from "vitest";
import {
  appendFiles,
  inferredEpisode,
  reservationFor,
  restoreDraft,
  rowProblem,
  runUploadQueue,
  serializeDraft,
  type BatchRow,
} from "./batch-import";
import { fileProblem, videoContentType } from "./upload";
import type { Episode } from "./types";
const options = {
  max_episodes: 5,
  max_file_bytes: 500 * 1048576,
  content_types: {},
};
const file = (name: string, lastModified = 1) =>
  new File(["protocol-only fixture"], name, { lastModified });
const episode = {
  id: "empty",
  episode_no: 1,
  title: "原有标题",
  state: "pending",
  duration_ms: null,
  source_media_asset_id: null,
  current_script_id: null,
  review_completed_at: null,
  updated_at: null,
} satisfies Episode;

describe("batch assignment", () => {
  it("sorts naturally, infers explicit episode numbers and ignores identical re-selections", () => {
    const result = appendFiles(
      [],
      [file("EP10.mp4"), file("EP2.mp4"), file("EP2.mp4"), file("第3集.webm")],
      [],
    );
    expect(result.rows.map((r) => r.episodeNo)).toEqual([2, 3, 10]);
    expect(result.duplicates).toBe(1);
    expect(inferredEpisode("示例短剧：第九季 第1集.mp4")).toBe(1);
    expect(inferredEpisode("episode_009.mov")).toBe(9);
    expect(inferredEpisode("2026-10-19.mp4")).toBeUndefined();
    expect(inferredEpisode("EP1001.mp4")).toBeUndefined();
  });
  it("uses the correct MIME even when the browser File.type is empty", () => {
    expect(videoContentType("a.MOV")).toBe("video/quicktime");
    expect(videoContentType("a.webm")).toBe("video/webm");
    expect(videoContentType("a.mkv")).toBe("video/x-matroska");
    expect(fileProblem({ name: "bad.txt", size: 10 }, 100)).toContain("非空");
    expect(fileProblem({ name: "a.mp4", size: 101 }, 100)).toContain("超过");
  });
  it("blocks conflicting numbers and content, explicitly reuses an empty episode", () => {
    const rows = appendFiles([], [file("第1集.mp4")], []).rows;
    expect(rowProblem(rows[0], rows, [episode], options)).toBe("");
    expect(reservationFor(rows, [episode]).items[0].episode_id).toBe("empty");
    expect(
      rowProblem(
        rows[0],
        rows,
        [{ ...episode, source_media_asset_id: "asset" }],
        options,
      ),
    ).toContain("已有素材");
    expect(
      rowProblem(
        rows[0],
        [...rows, { ...rows[0], id: "duplicate" }],
        [],
        options,
      ),
    ).toContain("重复");
    expect(
      rowProblem({ ...rows[0], episodeNo: 1.5 }, rows, [], options),
    ).toContain("整数");
  });
  it("restores request identities but requires original file re-selection after reload", () => {
    const rows = appendFiles([], [file("第1集.mp4")], []).rows;
    const reservation = reservationFor(rows, []);
    const raw = serializeDraft({
      rows: [{ ...rows[0], state: "uploading", episodeId: "fixed" }],
      reservation,
      reserved: true,
    });
    expect(raw).not.toContain('"file":');
    const restored = restoreDraft(raw);
    expect(restored.reservation).toEqual(reservation);
    expect(restored.rows[0]).toMatchObject({
      episodeId: "fixed",
      state: "paused",
      file: undefined,
    });
    expect(() => restoreDraft('{"rows":42}')).toThrow();
  });
});

describe("sequential upload queue", () => {
  const queue = () =>
    appendFiles(
      [],
      [file("EP1.mp4"), file("EP2.mp4"), file("EP3.mp4")],
      [],
    ).rows.map((r) => ({ ...r, episodeId: `episode-${r.episodeNo}` }));
  it("continues after failure, skips finished items and reuses episode IDs on retry", async () => {
    let rows = queue();
    const visited: string[] = [];
    const update = (id: string, patch: Partial<BatchRow>) => {
      rows = rows.map((r) => (r.id === id ? { ...r, ...patch } : r));
    };
    const upload = vi.fn(async (id: string) => {
      visited.push(id);
      if (id === "episode-2") throw new Error("connection lost");
      return { job_id: id, media_asset_id: id, state: "validating" };
    });
    await runUploadQueue(rows, new AbortController().signal, upload, update);
    expect(visited).toEqual(["episode-1", "episode-2", "episode-3"]);
    expect(rows.map((r) => r.state)).toEqual([
      "uploaded",
      "failed",
      "uploaded",
    ]);
    const retry = vi.fn(async (id: string) => ({
      job_id: id,
      media_asset_id: id,
      state: "validating",
    }));
    await runUploadQueue(rows, new AbortController().signal, retry, update);
    expect(retry).toHaveBeenCalledTimes(1);
    expect(retry.mock.calls[0][0]).toBe("episode-2");
    expect(rows.every((r) => r.state === "uploaded")).toBe(true);
  });
  it("pauses the current item and never starts the next", async () => {
    let rows = queue();
    const abort = new AbortController();
    const update = (id: string, patch: Partial<BatchRow>) => {
      rows = rows.map((r) => (r.id === id ? { ...r, ...patch } : r));
    };
    const upload = vi.fn(async () => {
      abort.abort();
      throw new DOMException("paused", "AbortError");
    });
    await runUploadQueue(rows, abort.signal, upload, update);
    expect(upload).toHaveBeenCalledTimes(1);
    expect(rows.map((r) => r.state)).toEqual(["paused", "waiting", "waiting"]);
  });
});

describe("bounded whole-series transfer", () => {
  it("starts three independent files before any finishes, then admits the fourth", async () => {
    const rows = appendFiles(
      [],
      [file("EP1.mp4"), file("EP2.mp4"), file("EP3.mp4"), file("EP4.mp4")],
      [],
    ).rows.map((r) => ({ ...r, episodeId: `e${r.episodeNo}` }));
    let active = 0,
      peak = 0;
    const releases: (() => void)[] = [];
    const started: string[] = [];
    const upload = vi.fn(async (id: string) => {
      started.push(id);
      active++;
      peak = Math.max(peak, active);
      await new Promise<void>((resolve) => releases.push(resolve));
      active--;
      return { job_id: id, media_asset_id: id, state: "validating" };
    });
    const done = runUploadQueue(
      rows,
      new AbortController().signal,
      upload,
      () => {},
    );
    expect(started).toEqual(["e1", "e2", "e3"]);
    releases[0]();
    await vi.waitFor(() => expect(started).toEqual(["e1", "e2", "e3", "e4"]));
    releases.slice(1).forEach((release) => release());
    await done;
    expect(peak).toBe(3);
  });
});
