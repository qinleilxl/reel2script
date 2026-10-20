import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Camera, Upload, X } from "lucide-react";
import { api } from "../lib/api/client";
import { Button } from "./ui/button";
import type { Paged, EpisodeSummary } from "../lib/product";
export function ImagePicker({
  value,
  onChange,
  projectId,
  label,
  onBusy,
}: {
  value: string | null;
  onChange: (id: string | null) => void;
  projectId?: string;
  label: string;
  onBusy?: (v: boolean) => void;
}) {
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [frames, setFrames] = useState(false),
    [episodeId, setEpisodeId] = useState(""),
    [at, setAt] = useState(0);
  const episodes = useQuery({
    queryKey: ["image-episodes", projectId],
    queryFn: () =>
      api<Paged<EpisodeSummary>>(
        `/projects/${projectId}/episode-summaries?page_size=200`,
      ),
    enabled: !!projectId && frames,
  });
  async function perform(operation: () => Promise<{ id: string }>) {
    setBusy(true);
    onBusy?.(true);
    setError("");
    try {
      onChange((await operation()).id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      onBusy?.(false);
    }
  }
  return (
    <div className="image-picker">
      <span className="image-picker-label">{label}（选填）</span>
      <div className="image-picker-row">
        {value ? (
          <div className="image-picker-preview">
            <img src={`/api/v1/images/${value}`} alt={label} />
            <button
              type="button"
              aria-label={`移除${label}`}
              disabled={busy}
              onClick={() => onChange(null)}
            >
              <X size={12} />
            </button>
          </div>
        ) : (
          <div className="image-picker-placeholder">
            <Camera size={24} />
          </div>
        )}
        <div>
          <label className="button button-outline image-upload-label">
            <Upload size={14} />
            {busy ? "处理中…" : "上传图片"}
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              disabled={busy}
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (!file) return;
                void perform(async () => {
                  const bitmap = await createImageBitmap(file);
                  try {
                    const ratio = Math.min(
                      1,
                      1200 / Math.max(bitmap.width, bitmap.height),
                    );
                    const canvas = document.createElement("canvas");
                    canvas.width = Math.round(bitmap.width * ratio);
                    canvas.height = Math.round(bitmap.height * ratio);
                    canvas
                      .getContext("2d")!
                      .drawImage(bitmap, 0, 0, canvas.width, canvas.height);
                    const blob = await new Promise<Blob>((resolve, reject) =>
                      canvas.toBlob(
                        (value) =>
                          value
                            ? resolve(value)
                            : reject(new Error("图片无法处理")),
                        "image/webp",
                        0.82,
                      ),
                    );
                    if (blob.size > 650000)
                      throw new Error("图片压缩后仍过大，请选择较小图片。");
                    const data = await new Promise<string>(
                      (resolve, reject) => {
                        const reader = new FileReader();
                        reader.onload = () =>
                          resolve(String(reader.result).split(",")[1]);
                        reader.onerror = () =>
                          reject(new Error("无法读取图片"));
                        reader.readAsDataURL(blob);
                      },
                    );
                    return api<{ id: string }>("/images", {
                      method: "POST",
                      body: { data },
                    });
                  } finally {
                    bitmap.close();
                  }
                });
              }}
            />
          </label>
          {projectId && (
            <Button
              type="button"
              variant="ghost"
              disabled={busy}
              onClick={() => setFrames(!frames)}
            >
              使用视频画面
            </Button>
          )}
          <small>JPG / PNG / WebP，自动压缩后保存</small>
        </div>
      </div>
      {frames && (
        <div className="frame-picker">
          <label>
            选择剧集
            <select
              value={episodeId}
              disabled={busy}
              onChange={(e) => setEpisodeId(e.target.value)}
            >
              <option value="">选择已准备的视频</option>
              {episodes.data?.items
                .filter((e) => e.duration_ms)
                .map((e) => (
                  <option key={e.id} value={e.id}>
                    第 {e.episode_no} 集 {e.title}
                  </option>
                ))}
            </select>
          </label>
          <label>
            画面时间（毫秒）
            <input
              type="number"
              value={at}
              min={0}
              max={
                (episodes.data?.items.find((e) => e.id === episodeId)
                  ?.duration_ms ?? 1) - 1
              }
              onChange={(e) => setAt(Number(e.target.value))}
            />
          </label>
          <Button
            type="button"
            variant="outline"
            disabled={busy || !episodeId}
            onClick={() =>
              void perform(() =>
                api(`/episodes/${episodeId}/reference-images`, {
                  method: "POST",
                  body: { at_ms: at },
                }),
              )
            }
          >
            <Camera size={14} />
            使用这一帧
          </Button>
          <small>仅选取真实视频画面，不执行人物识别。</small>
        </div>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
