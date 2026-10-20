import type { Episode } from "./types";
import {
  fileIdentity,
  fileProblem,
  type ImportOptions,
  type UploadResult,
} from "./upload";

export type BatchRow = {
  id: string;
  name: string;
  size: number;
  lastModified: number;
  episodeNo: number;
  title: string;
  file?: File;
  episodeId?: string;
  jobId?: string | null;
  state: "waiting" | "uploading" | "paused" | "failed" | "uploaded";
  bytes: number;
  error: string;
};
export type Reservation = {
  key: string;
  items: { episode_no: number; title: string; episode_id?: string }[];
};
export type BatchDraft = {
  rows: BatchRow[];
  reservation?: Reservation;
  reserved: boolean;
  autoGenerate?: boolean;
  quality?: "fast" | "balanced" | "accurate";
  generationKey?: string;
  generationBatchId?: string;
};
export function inferredEpisode(name: string): number | undefined {
  const stem = name.replace(/\.[^.]+$/, "");
  const value =
    stem.match(/第\s*(\d+)\s*[集话]/i)?.[1] ??
    stem.match(/(?:^|[\s_.-])(?:ep(?:isode)?[\s_.-]*)(\d+)(?!\d)/i)?.[1] ??
    stem.match(/^(\d+)$/)?.[1];
  const n = Number(value);
  return Number.isInteger(n) && n >= 1 && n <= 1000 ? n : undefined;
}
export function appendFiles(
  rows: BatchRow[],
  files: File[],
  episodes: Episode[],
) {
  const next = [...rows];
  let duplicates = 0;
  const identities = new Set(
    rows.map((r) =>
      fileIdentity({
        name: r.name,
        size: r.size,
        lastModified: r.lastModified,
      }),
    ),
  );
  const used = new Set([
    ...episodes.map((e) => e.episode_no),
    ...rows.map((r) => r.episodeNo),
  ]);
  let n = Math.max(0, ...used) + 1;
  for (const file of [...files].sort((a, b) => {
    const an = inferredEpisode(a.name),
      bn = inferredEpisode(b.name);
    if (an !== undefined || bn !== undefined) {
      if (an === undefined) return 1;
      if (bn === undefined) return -1;
      if (an !== bn) return an - bn;
    }
    return a.name.localeCompare(b.name, "zh-CN", { numeric: true });
  })) {
    const identity = fileIdentity(file);
    if (identities.has(identity)) {
      duplicates++;
      continue;
    }
    const episodeNo = inferredEpisode(file.name) ?? n;
    used.add(episodeNo);
    while (used.has(n)) n++;
    identities.add(identity);
    next.push({
      id: crypto.randomUUID(),
      name: file.name,
      size: file.size,
      lastModified: file.lastModified,
      episodeNo,
      title: file.name.replace(/\.[^.]+$/, "").slice(0, 200),
      file,
      state: "waiting",
      bytes: 0,
      error: "",
    });
  }
  return { rows: next, duplicates };
}
export function rowProblem(
  row: BatchRow,
  rows: BatchRow[],
  episodes: Episode[],
  options: ImportOptions,
) {
  const problem = fileProblem(
    { name: row.name, size: row.size },
    options.max_file_bytes,
  );
  if (problem) return problem;
  if (
    !Number.isInteger(row.episodeNo) ||
    row.episodeNo < 1 ||
    row.episodeNo > 1000
  )
    return "集数应为 1–1000 的整数。";
  if (rows.some((r) => r.id !== row.id && r.episodeNo === row.episodeNo))
    return "集数重复，请调整。";
  const existing = episodes.find((e) => e.episode_no === row.episodeNo);
  if (
    existing &&
    (existing.source_media_asset_id ||
      existing.duration_ms ||
      existing.current_script_id ||
      !["pending", "failed", "cancelled", "blocked"].includes(existing.state))
  )
    return "这一集已有素材或正在处理，请调整集数。";
  if (!row.file) return "请重新选择原文件以继续。";
  return "";
}
export function reservationFor(
  rows: BatchRow[],
  episodes: Episode[],
): Reservation {
  return {
    key: crypto.randomUUID(),
    items: rows.map((r) => ({
      episode_no: r.episodeNo,
      title: r.title.trim(),
      ...(episodes.find((e) => e.episode_no === r.episodeNo)
        ? { episode_id: episodes.find((e) => e.episode_no === r.episodeNo)!.id }
        : {}),
    })),
  };
}
export function serializeDraft(draft: BatchDraft) {
  return JSON.stringify({
    ...draft,
    rows: draft.rows.map(({ file: _file, ...row }) => row),
  });
}
export function restoreDraft(raw: string | null): BatchDraft {
  if (!raw) return { rows: [], reserved: false };
  const draft = JSON.parse(raw) as BatchDraft;
  if (
    !Array.isArray(draft.rows) ||
    typeof draft.reserved !== "boolean" ||
    draft.rows.some(
      (r) =>
        !r.id ||
        typeof r.name !== "string" ||
        typeof r.size !== "number" ||
        typeof r.lastModified !== "number" ||
        !Number.isInteger(r.episodeNo),
    )
  )
    throw new Error("批次记录损坏，无法恢复。");
  return {
    ...draft,
    rows: draft.rows.map((row) => ({
      ...row,
      file: undefined,
      state: row.state === "uploading" ? "paused" : row.state,
    })),
  };
}
// A failed item never stops other files; an explicit pause does. Retries reuse the same episode.
export async function runUploadQueue(
  rows: BatchRow[],
  signal: AbortSignal,
  upload: (
    episodeId: string,
    file: File,
    signal: AbortSignal,
    progress: (n: number) => void,
  ) => Promise<UploadResult>,
  update: (id: string, patch: Partial<BatchRow>) => void,
  concurrency = 3,
) {
  let index = 0;
  async function worker() {
    while (index < rows.length) {
      if (signal.aborted) break;
      const row = rows[index++];
      if (row.state === "uploaded" || !row.file || !row.episodeId) continue;
      update(row.id, { state: "uploading", error: "" });
      try {
        const result = await upload(row.episodeId, row.file, signal, (bytes) =>
          update(row.id, { bytes }),
        );
        update(row.id, {
          state: "uploaded",
          bytes: row.size,
          jobId: result.job_id,
          error: "",
        });
      } catch (e) {
        update(row.id, {
          state: signal.aborted ? "paused" : "failed",
          error: (e as Error).message,
        });
      }
    }
  }
  await Promise.all(
    Array.from({ length: Math.min(concurrency, rows.length) }, worker),
  );
}
