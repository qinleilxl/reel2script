import { describe, it, expect } from "vitest";
import {
  mergeManifest,
  moveRow,
  restoredWorkspace,
  serializeWorkspace,
  associatedFiles,
  type ImportManifest,
  type ImportRow,
} from "./import-workspace";
const manifest: ImportManifest = {
  project_id: "project",
  order_token: "token",
  active_generation: false,
  active_batch: null,
  episodes: [
    {
      id: "a",
      episode_no: 1,
      title: "已导入",
      state: "ready",
      duration_ms: 2000,
      source_media_asset_id: "asset",
      current_script_id: "current",
      review_completed_at: null,
      updated_at: null,
      filename: "原片.mp4",
      size_bytes: 42,
    },
    {
      id: "b",
      episode_no: 2,
      title: "空集",
      state: "pending",
      duration_ms: null,
      source_media_asset_id: null,
      current_script_id: null,
      review_completed_at: null,
      updated_at: null,
      filename: null,
      size_bytes: null,
    },
  ],
};
describe("unified import manifest", () => {
  it("retains existing videos alongside new files and unsaved order/title through status refreshes", () => {
    const initial = mergeManifest([], manifest);
    const newRow: ImportRow = {
      id: "new",
      episodeNo: 3,
      name: "EP3.mp4",
      title: "新增",
      size: 4,
      lastModified: 2,
      state: "waiting",
      bytes: 0,
      error: "",
      origin: "new",
      file: new File(["real"], "EP3.mp4", { lastModified: 2 }),
    };
    const reordered = moveRow([...initial, newRow], "new", "a").map((r) =>
      r.id === "a" ? { ...r, title: "本机修改" } : r,
    );
    const merged = mergeManifest(reordered, {
      ...manifest,
      episodes: manifest.episodes.map((e) => ({
        ...e,
        state: "analyzing_omni",
      })),
    });
    expect(merged.map((r) => r.id)).toEqual(["new", "a", "b"]);
    expect(merged[1].title).toBe("本机修改");
    expect(merged[1].state).toBe("uploaded");
    expect(merged[0].file).toBe(newRow.file);
  });
  it("restores server ordering explicitly without losing new local files", () => {
    const initial = mergeManifest([], manifest);
    expect(
      mergeManifest(moveRow(initial, "b", "a"), manifest, true).map(
        (r) => r.episodeId,
      ),
    ).toEqual(["a", "b"]);
  });
  it("drops old automatic-generation requests during v1 migration and safely matches an already-reserved empty episode", () => {
    const old = restoredWorkspace(
      JSON.stringify({
        rows: [
          {
            id: "old",
            name: "EP2.mp4",
            title: "空集",
            size: 4,
            lastModified: 2,
            episodeNo: 2,
            state: "uploading",
            bytes: 1,
            error: "",
          },
        ],
        reserved: false,
        reservation: { key: "old", items: [] },
        generationKey: "never-replay-ai",
      }),
    );
    expect(old.reservation).toBeUndefined();
    expect((old as { generationKey?: string }).generationKey).toBeUndefined();
    const merged = mergeManifest(old.rows, manifest);
    expect(merged.filter((r) => r.episodeId === "b")).toHaveLength(1);
    expect(merged.find((r) => r.id === "old")?.state).toBe("paused");
  });
  it("persists request keys but never file bytes, then requires exact original association", () => {
    const file = new File(["real"], "EP3.mp4", { lastModified: 42 });
    const row: ImportRow = {
      id: "new",
      episodeNo: 3,
      name: file.name,
      size: file.size,
      lastModified: 42,
      title: "新增",
      state: "uploading",
      bytes: 1,
      error: "",
      origin: "new",
      file,
    };
    const raw = serializeWorkspace({
      rows: [row],
      quality: "balanced",
      baseToken: "pinned",
    });
    expect(raw).not.toContain('"file":');
    const restored = restoredWorkspace(raw);
    expect(restored.rows[0].state).toBe("paused");
    expect(associatedFiles(restored.rows, [file])[0].file).toBe(file);
    expect(
      associatedFiles(restored.rows, [
        new File(["other"], "EP3.mp4", { lastModified: 42 }),
      ])[0].file,
    ).toBeUndefined();
  });
});

it("recovers an old unknown authorization confirmation by its original key instead of replaying a changed body", () => {
  const restored = restoredWorkspace(
    JSON.stringify({
      rows: [],
      quality: "balanced",
      confirmation: {
        key: "original-intent",
        body: { expected_token: "old", items: [], authorized: true },
      },
    }),
  );
  expect(restored.confirmation).toBeUndefined();
  expect(restored.legacyConfirmation).toEqual({ key: "original-intent" });
  expect(serializeWorkspace(restored)).not.toContain("authorized");
});
