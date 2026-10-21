import { useState } from "react";

import { useOutletContext, useSearchParams } from "react-router-dom";

import { useQuery } from "@tanstack/react-query";

import { ArrowRight, Download, FileText } from "lucide-react";

import { api } from "../../lib/api/client";

import { Button } from "../../components/ui/button";

import { ErrorBanner } from "../Library";

import {
  readPreferences,
  type EpisodeSummary,
  type ExportPreview,
  type Overview,
  type Paged,
  type Preferences,
} from "../../lib/product";
import { Empty, Loading } from "./shared";

export function ProjectExport({ userId }: { userId: string }) {
  const { project } = useOutletContext<Overview>();
  const [params] = useSearchParams();
  const [format, setFormat] = useState(readPreferences(userId).exportFormat),
    [filter, setFilter] = useState("all"),
    [mode, setMode] = useState(params.has("episodes") ? "selected" : "all"),
    [selected, setSelected] = useState(
      new Set((params.get("episodes") ?? "").split(",").filter(Boolean)),
    ),
    [from, setFrom] = useState(1),
    [to, setTo] = useState(project.episode_count || 1),
    [exportId, setExportId] = useState<string | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const episodes = useQuery({
    queryKey: ["export-episodes", project.id],
    queryFn: () =>
      api<Paged<EpisodeSummary>>(
        `/projects/${project.id}/episode-summaries?page_size=200`,
      ),
  });
  const rows = episodes.data?.items ?? [];
  const ids = rows
    .filter(
      (e) =>
        mode === "all" ||
        (mode === "range"
          ? e.episode_no >= from && e.episode_no <= to
          : selected.has(e.id)),
    )
    .map((e) => e.id);
  const key = ids.join(",");
  const preview = useQuery({
    queryKey: ["export-preview", project.id, key, filter, format],
    enabled: ids.length > 0,
    queryFn: () =>
      api<ExportPreview>(`/projects/${project.id}/exports/preview`, {
        method: "POST",
        body: { episode_ids: ids, format, filter },
      }),
  });
  const exported = useQuery({
    queryKey: ["export", exportId],
    queryFn: () =>
      api<{ state: string; url: string | null; expires_in: number }>(
        `/exports/${exportId}`,
      ),
    enabled: !!exportId,
    refetchInterval: (q) =>
      q.state.data?.state === "ready"
        ? Math.max(30000, q.state.data.expires_in * 800)
        : q.state.data?.state === "failed"
          ? false
          : 1500,
  });
  return (
    <>
      <div className="section-intro">
        <h2>导出中心</h2>
        <p>选择当前稿的范围与格式，导出内容以提交时为准。</p>
      </div>
      <div className="export-columns">
        <section className="product-card export-options">
          <h3>导出范围</h3>
          <div className="segmented-control">
            {[
              ["all", "整部"],
              ["selected", "选集"],
              ["range", "连续区间"],
            ].map(([v, label]) => (
              <button
                key={v}
                className={mode === v ? "active" : ""}
                onClick={() => setMode(v)}
              >
                {label}
              </button>
            ))}
          </div>
          {mode === "range" && (
            <div className="form-grid">
              <label>
                从第几集
                <input
                  type="number"
                  min={1}
                  value={from}
                  onChange={(e) => setFrom(Number(e.target.value))}
                />
              </label>
              <label>
                到第几集
                <input
                  type="number"
                  min={from}
                  value={to}
                  onChange={(e) => setTo(Number(e.target.value))}
                />
              </label>
            </div>
          )}
          {mode === "selected" && (
            <div className="export-selection">
              {rows.map((e) => (
                <label className="check-row" key={e.id}>
                  <input
                    type="checkbox"
                    checked={selected.has(e.id)}
                    onChange={() =>
                      setSelected((prev) => {
                        const n = new Set(prev);
                        n.has(e.id) ? n.delete(e.id) : n.add(e.id);
                        return n;
                      })
                    }
                  />
                  <span>
                    第 {e.episode_no} 集
                    {!e.current_script_id ? " · 未生成" : ""}
                  </span>
                </label>
              ))}
            </div>
          )}
          <h3>文件格式</h3>
          <div className="export-formats">
            {[
              ["docx", "Word 剧本", "标准分场剧本正文"],
              ["json", "JSON", "包含原始识读与来源"],
              ["txt", "纯文本", "便于复制与文字处理"],
              ["srt", "字幕 ZIP", "每集独立的 SRT 时间轴"],
            ].map(([value, label, text]) => (
              <label className={format === value ? "selected" : ""} key={value}>
                <input
                  type="radio"
                  name="export-format"
                  value={value}
                  checked={format === value}
                  onChange={() =>
                    setFormat(value as Preferences["exportFormat"])
                  }
                />
                <FileText size={20} />
                <span>
                  <strong>{label}</strong>
                  <small>{text}</small>
                </span>
              </label>
            ))}
          </div>
          <label>
            条目范围
            <select
              aria-label="导出条目范围"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            >
              <option value="all">全部当前结果</option>
              <option value="exclude_pending">排除待确认条目</option>
              <option value="confirmed">仅人工确认条目</option>
            </select>
          </label>
          {preview.data && (
            <div className="export-summary">
              <p>
                已选 {preview.data.selected_count} 集 · 有稿{" "}
                {preview.data.available_count} 集
              </p>
              <p>
                本格式导出 {preview.data.exportable_count} 条，筛选省略{" "}
                {preview.data.omitted_count} 条
              </p>
              {!!preview.data.missing.length && (
                <>
                  <p className="warning-text">
                    未生成：
                    {preview.data.missing
                      .map((e) => `第${e.episode_no}集`)
                      .join("、")}
                  </p>
                  <Button
                    variant="outline"
                    onClick={() => {
                      setMode("selected");
                      setSelected(
                        new Set(
                          ids.filter(
                            (id) =>
                              !preview.data!.missing.some(
                                (e) => e.episode_id === id,
                              ),
                          ),
                        ),
                      );
                    }}
                  >
                    排除这些未生成剧集
                  </Button>
                </>
              )}
            </div>
          )}
          {(error || exported.data?.state === "failed") && (
            <p className="error" role="alert">
              {error || "导出失败，请重新导出。"}
            </p>
          )}
          <Button
            disabled={
              busy ||
              !ids.length ||
              !preview.data ||
              !!preview.data.missing.length ||
              !preview.data.exportable_count
            }
            onClick={async () => {
              setBusy(true);
              setError("");
              setExportId(null);
              try {
                const result = await api<{ export_id: string }>(
                  `/projects/${project.id}/exports`,
                  {
                    method: "POST",
                    body: {
                      episode_ids: ids,
                      format,
                      filter,
                      preview_token: preview.data?.input_token,
                    },
                  },
                );
                setExportId(result.export_id);
              } catch (e) {
                setError((e as Error).message);
                void preview.refetch();
              } finally {
                setBusy(false);
              }
            }}
          >
            <Download size={16} />
            {busy ? "正在提交…" : "导出文件"}
          </Button>
          {exportId &&
            (exported.data?.state === "ready" ? (
              <Button variant="outline" asChild>
                <a
                  href={exported.data.url!}
                  target="_blank"
                  rel="noreferrer"
                  download
                >
                  下载文件
                  <ArrowRight size={15} />
                </a>
              </Button>
            ) : exported.data?.state !== "failed" ? (
              <p className="muted" role="status">
                正在生成文件，可继续处理其他内容。
              </p>
            ) : null)}
        </section>
        <section className="product-card export-preview">
          <div className="card-heading">
            <h2>内容预览</h2>
            <span className="muted">当前稿</span>
          </div>
          <ErrorBanner
            error={preview.error ?? episodes.error}
            retry={() => void preview.refetch()}
          />
          {episodes.isPending || preview.isFetching ? (
            <Loading />
          ) : preview.data?.episodes.length ? (
            <article
              className={`screenplay-paper ${format === "json" || format === "srt" ? "data-preview" : ""}`}
            >
              {format === "srt" && (
                <p className="muted">
                  ZIP 内每集独立输出，以下按文件名展示实际字幕内容。
                </p>
              )}
              <div className="preview-prose">{preview.data.preview_text}</div>
            </article>
          ) : (
            <Empty
              title="选择有当前稿的剧集"
              text="导出不会自动生成缺失内容。"
            />
          )}
        </section>
      </div>
    </>
  );
}
