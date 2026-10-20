import { api, ApiError } from "./api/client";

export type ImportOptions = {
  max_episodes: number;
  max_file_bytes: number;
  content_types: Record<string, string>;
};
export const videoTypes: Record<string, string> = {
  ".mp4": "video/mp4",
  ".mov": "video/quicktime",
  ".mkv": "video/x-matroska",
  ".webm": "video/webm",
};
export const fileIdentity = (
  file: Pick<File, "name" | "size" | "lastModified">,
) => JSON.stringify([file.name, file.size, file.lastModified]);
export const videoContentType = (name: string) =>
  videoTypes[name.slice(name.lastIndexOf(".")).toLowerCase()];
export function fileProblem(
  file: Pick<File, "name" | "size">,
  maxBytes: number,
) {
  if (!videoContentType(file.name) || !file.size)
    return "请选择非空的 MP4、MOV、MKV 或 WebM 视频。";
  if (file.name.length > 255) return "文件名过长，请缩短到 255 字符以内。";
  if (file.size > maxBytes)
    return `视频超过 ${Math.floor(maxBytes / 1048576)} MiB，请先压缩或拆分后导入。`;
  return "";
}
export const bytesLabel = (bytes: number) =>
  bytes >= 1073741824
    ? `${(bytes / 1073741824).toFixed(1)} GiB`
    : `${(bytes / 1048576).toFixed(1)} MiB`;

type Parts = { PartNumber: number; ETag: string }[];
type SavedUpload = {
  initiateKey: string;
  upload_id?: string;
  parts: Parts;
  uploaded?: boolean;
  etag?: string;
};
type UploadPlan = {
  upload_id: string;
  strategy: "put" | "multipart";
  url: string | null;
  parts: { part_number: number; url: string }[];
  part_size: number;
};
export type UploadResult = {
  job_id: string | null;
  media_asset_id: string;
  state: string;
};
const paused = () =>
  new DOMException("上传已暂停，可继续未完成的上传。", "AbortError");
function checkSignal(signal: AbortSignal) {
  if (signal.aborted) throw paused();
}

function uploadBytes(
  url: string,
  body: Blob,
  type: string | undefined,
  progress: (n: number) => void,
  signal: AbortSignal,
): Promise<string | null> {
  checkSignal(signal);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const abort = () => xhr.abort();
    const finish = (error?: Error, etag?: string | null) => {
      signal.removeEventListener("abort", abort);
      xhr.onload = xhr.onerror = xhr.onabort = xhr.ontimeout = null;
      xhr.upload.onprogress = null;
      if (error) reject(error);
      else resolve(etag ?? null);
    };
    xhr.open("PUT", url);
    xhr.timeout = 300000;
    if (type) xhr.setRequestHeader("Content-Type", type);
    xhr.upload.onprogress = (e) => progress(e.loaded);
    xhr.onerror = () =>
      finish(new Error("上传连接中断，请重试。已完成分片会保留。"));
    xhr.ontimeout = () => finish(new Error("上传超时，请检查网络后重试。"));
    xhr.onabort = () => finish(paused());
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? finish(undefined, xhr.getResponseHeader("ETag"))
        : finish(
            new Error(
              `视频上传失败（${xhr.status}），请重试或检查私有存储配置。`,
            ),
          );
    signal.addEventListener("abort", abort, { once: true });
    xhr.send(body);
  });
}

// Only session identities and finished part ETags are saved, never signed URLs or file bytes.
// Persist BEFORE each write so a lost response can be replayed with the same business key.
export async function uploadVideo(
  episodeId: string,
  file: File,
  signal: AbortSignal,
  progress: (bytes: number) => void,
): Promise<UploadResult> {
  const key = `upload:${episodeId}:${file.name}:${file.size}:${file.lastModified}`;
  let saved: SavedUpload;
  try {
    saved = JSON.parse(localStorage.getItem(key) ?? "null") ?? {
      initiateKey: crypto.randomUUID(),
      parts: [],
    };
  } catch {
    throw new Error(
      "本地上传记录无法读取，请在浏览器清理该文件的上传记录后重试。",
    );
  }
  // Compatibility with uploads started before the batch importer was introduced.
  saved.initiateKey ??= crypto.randomUUID();
  const persist = () => localStorage.setItem(key, JSON.stringify(saved));
  persist();
  checkSignal(signal);
  let plan: UploadPlan | undefined;
  if (saved.upload_id) {
    try {
      const current = await api<
        UploadPlan | (UploadResult & { status: "completed" })
      >(`/uploads/${saved.upload_id}`);
      if ("status" in current && current.status === "completed") {
        progress(file.size);
        localStorage.removeItem(key);
        return current;
      }
      plan = current as UploadPlan;
    } catch (e) {
      if (!(e instanceof ApiError && e.code === "UPLOAD_EXPIRED")) throw e;
      saved = { initiateKey: crypto.randomUUID(), parts: [] };
      persist();
    }
  }
  checkSignal(signal);
  if (!plan) {
    plan = await api<UploadPlan>("/uploads/initiate", {
      method: "POST",
      key: saved.initiateKey,
      body: {
        episode_id: episodeId,
        filename: file.name,
        content_type: videoContentType(file.name),
        size_bytes: file.size,

      },
    });
    saved.upload_id = plan.upload_id;
    persist();
  }
  checkSignal(signal);
  let complete = 0;
  if (!saved.uploaded) {
    if (plan.strategy === "put") {
      const etag = await uploadBytes(
        plan.url!,
        file,
        videoContentType(file.name),
        progress,
        signal,
      );
      if (etag) saved.etag = etag;
    } else {
      const pending = plan.parts.filter((part) => {
        if (!saved.parts.some((p) => p.PartNumber === part.part_number))
          return true;
        complete += Math.min(
          plan!.part_size,
          file.size - (part.part_number - 1) * plan!.part_size,
        );
        return false;
      });
      const inFlight = new Map<number, number>();
      const emit = () =>
        progress(complete + [...inFlight.values()].reduce((a, b) => a + b, 0));
      const partsAbort = new AbortController();
      const stop = () => partsAbort.abort();
      signal.addEventListener("abort", stop, { once: true });
      let cursor = 0;
      let firstError: unknown;
      const worker = async () => {
        while (cursor < pending.length) {
          checkSignal(signal);
          checkSignal(partsAbort.signal);
          const part = pending[cursor++];
          const blob = file.slice(
            (part.part_number - 1) * plan!.part_size,
            part.part_number * plan!.part_size,
          );
          let etag: string | null = null;
          try {
            for (let attempt = 0; attempt < 3; attempt++) {
              try {
                etag = await uploadBytes(
                  part.url,
                  blob,
                  undefined,
                  (n) => {
                    inFlight.set(part.part_number, n);
                    emit();
                  },
                  partsAbort.signal,
                );
                break;
              } catch (e) {
                if (partsAbort.signal.aborted || attempt === 2) throw e;
                inFlight.set(part.part_number, 0);
                emit();
                await new Promise((resolve) =>
                  setTimeout(resolve, 500 * 2 ** attempt),
                );
              }
            }
            if (!etag)
              throw new Error(
                "存储未返回分片校验信息，请检查 R2 CORS ExposeHeaders 的 ETag 配置。",
              );
            saved.parts.push({ PartNumber: part.part_number, ETag: etag });
            persist();
            complete += blob.size;
            inFlight.delete(part.part_number);
            emit();
          } catch (e) {
            firstError ??= e;
            partsAbort.abort();
            throw e;
          }
        }
      };
      try {
        emit();
        // At most three PUTs per file, three files per batch: nine connections total.
        const results = await Promise.allSettled(
          Array.from({ length: Math.min(3, pending.length) }, worker),
        );
        if (firstError) throw firstError;
        const failed = results.find((r) => r.status === "rejected");
        if (failed?.status === "rejected") throw failed.reason;
      } finally {
        signal.removeEventListener("abort", stop);
      }
    }
    saved.uploaded = true;
    persist();
  }
  checkSignal(signal);
  const result = await api<UploadResult>(
    `/uploads/${plan.upload_id}/complete`,
    {
      method: "POST",
      key: `complete:${plan.upload_id}`,
      body: {
        parts: [...saved.parts].sort((a, b) => a.PartNumber - b.PartNumber),
        ...(saved.etag ? { etag: saved.etag } : {}),
      },
    },
  );
  progress(file.size);
  localStorage.removeItem(key);
  return result;
}
