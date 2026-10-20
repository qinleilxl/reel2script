import type { Episode } from "./types";
import type { BatchRow } from "./batch-import";
import { fileIdentity } from "./upload";
export type ImportEpisode = Episode & {
  filename: string | null;
  size_bytes: number | null;
  prepare_job_id?: string | null;
  prepare_error?: { message: string } | null;
};
export type ImportManifest = {
  project_id: string;
  order_token: string;
  active_generation: boolean;
  active_batch: { id: string; state: string } | null;
  episodes: ImportEpisode[];
};
export type ImportRow = BatchRow & {
  origin: "existing" | "new";
  legacyEpisodeNo?: number;
};
export type Workspace = {
  rows: ImportRow[];
  baseToken?: string;
  quality: "fast" | "balanced" | "accurate";
  reservation?: {
    key: string;
    body: {
      expected_token: string;
      items: { client_id: string; title: string }[];
    };
  };
  confirmation?: {
    key: string;
    body: {
      expected_token: string;
      items: { episode_id: string; title: string }[];
      quality: string;
    };
  };
  legacyConfirmation?: { key: string };
  save?: {
    key: string;
    body: {
      expected_token: string;
      items: { episode_id: string; title: string }[];
    };
  };
};
export function restoredWorkspace(raw: string | null): Workspace {
  if (!raw) return { rows: [], quality: "balanced" };
  const value = JSON.parse(raw);
  if (!Array.isArray(value.rows)) throw new Error("素材草稿记录无法读取");
  // Old unknown POST outcomes must be read by their original key before any fresh intent.
  if (value.confirmation?.body && "authorized" in value.confirmation.body) {
    value.legacyConfirmation = { key: value.confirmation.key };
    delete value.confirmation;
  }
  return {
    ...(value.reserved === undefined ? value : { rows: value.rows }),
    quality: value.quality ?? "balanced",
    rows: value.rows.map((r: ImportRow) => ({
      ...r,
      file: undefined,
      legacyEpisodeNo:
        value.reserved !== undefined ? r.episodeNo : r.legacyEpisodeNo,
      origin: r.origin ?? (r.episodeId ? "existing" : "new"),
      state: r.state === "uploading" ? "paused" : r.state,
    })),
  };
}
export function serializeWorkspace(value: Workspace) {
  return JSON.stringify({
    ...value,
    rows: value.rows.map(({ file: _file, ...row }) => row),
  });
}
export function mergeManifest(
  rows: ImportRow[],
  manifest: ImportManifest,
  serverOrder = false,
) {
  rows = rows.map((row) => {
    if (row.episodeId || !row.legacyEpisodeNo) return row;
    const candidates = manifest.episodes.filter(
      (e) =>
        e.episode_no === row.legacyEpisodeNo &&
        e.title === row.title &&
        !e.source_media_asset_id,
    );
    return candidates.length === 1
      ? { ...row, episodeId: candidates[0].id }
      : row;
  });
  const saved = new Map(
    rows.filter((r) => r.episodeId).map((r) => [r.episodeId, r]),
  );
  const server = manifest.episodes.map(
    (e) =>
      saved.get(e.id) ??
      ({
        id: e.id,
        episodeId: e.id,
        name: e.filename || e.title || `第${e.episode_no}集素材`,
        title: e.title,
        size: e.size_bytes ?? 0,
        lastModified: 0,
        episodeNo: e.episode_no,
        state: e.source_media_asset_id ? "uploaded" : "waiting",
        bytes: e.source_media_asset_id ? (e.size_bytes ?? 0) : 0,
        error: "",
        origin: "existing",
      } as ImportRow),
  );
  let result = serverOrder
    ? [
        ...server.map((r) => ({
          ...r,
          title: manifest.episodes.find((e) => e.id === r.episodeId)!.title,
        })),
        ...rows.filter((r) => !r.episodeId),
      ]
    : [
        ...rows.filter(
          (r) =>
            !r.episodeId || manifest.episodes.some((e) => e.id === r.episodeId),
        ),
        ...server.filter((r) => !saved.has(r.episodeId)),
      ];
  if (!rows.length) result = server;
  return result.map((r, index) => {
    const e = manifest.episodes.find((e) => e.id === r.episodeId);
    return {
      ...r,
      episodeNo: index + 1,
      ...(e?.source_media_asset_id
        ? {
            state: "uploaded" as const,
            bytes: e.size_bytes ?? r.size,
            error: "",
          }
        : {}),
    };
  });
}
export function moveRow(rows: ImportRow[], id: string, target: string) {
  const next = [...rows];
  const from = next.findIndex((r) => r.id === id),
    to = next.findIndex((r) => r.id === target);
  if (from < 0 || to < 0 || from === to) return rows;
  next.splice(to, 0, next.splice(from, 1)[0]);
  return next.map((r, index) => ({ ...r, episodeNo: index + 1 }));
}
export function associatedFiles(rows: ImportRow[], files: File[]) {
  return rows.map((r) => {
    const file = files.find(
      (f) =>
        fileIdentity(f) ===
        fileIdentity({
          name: r.name,
          size: r.size,
          lastModified: r.lastModified,
        }),
    );
    return file && r.state !== "uploaded" ? { ...r, file } : r;
  });
}
