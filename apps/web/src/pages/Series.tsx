import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  ChevronDown,
  Download,
  LoaderCircle,
  Pause,
  Play,
  RotateCw,
  Upload,
  X,
} from "lucide-react";
import { api } from "../lib/api/client";
import { Button } from "../components/ui/button";
import { Dialog } from "../components/ui/dialog";
import { GenerationPreview } from "../components/GenerationPreview";
import { useGenerationPreview } from "../hooks/useGenerationPreview";
import { editorUrl } from "../lib/product";
import { type SeriesBatch, type ScriptBook, itemState } from "../lib/series";
import type { Screenplay } from "../lib/types";
import { ErrorBanner } from "./Library";
import { Loading, State } from "./product/shared";
function EpisodeReading({
  id,
  number,
  projectId,
  ready,
  jobId,
  running,
}: {
  id: string;
  number: number;
  projectId: string;
  ready: boolean;
  jobId?: string;
  running: boolean;
}) {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ["screenplay", id],
    queryFn: () => api<Screenplay>(`/episodes/${id}/screenplay`),
    enabled: ready,
    staleTime: 30000,
    gcTime: 60000,
  });
  const preview = useGenerationPreview(
    ready ? undefined : jobId,
    running,
    () => {
      void client.invalidateQueries({ queryKey: ["script-book", projectId] });
      void query.refetch();
    },
  );
  if (ready)
    return (
      <div className="series-expanded-body">
        <ErrorBanner error={query.error} retry={() => void query.refetch()} />
        {query.isPending ? (
          <Loading />
        ) : (
          <div className="preview-prose">{query.data?.text}</div>
        )}
        <Button variant="outline" asChild>
          <Link to={editorUrl(projectId, id)}>
            进入校对工作台
            <ArrowRight size={14} />
          </Link>
        </Button>
      </div>
    );
  return (
    <div className="series-expanded-body">
      {jobId ? (
        <GenerationPreview
          snapshot={preview.snapshot}
          connection={preview.connection}
          episodeNo={number}
          onSeek={() => {}}
        />
      ) : (
        <p className="muted">此集尚未生成当前稿。</p>
      )}
    </div>
  );
}
export function SeriesPage() {
  const { projectId = "" } = useParams();
  const client = useQueryClient();
  const [expanded, setExpanded] = useState(new Set<string>()),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [confirm, setConfirm] = useState(false),
    [quality, setQuality] = useState("balanced");
  const intent = useRef<{
    key: string;
    body: { episode_ids: string[]; quality: string };
  } | null>(null);
  const batches = useQuery({
    queryKey: ["series-batches", projectId],
    queryFn: () =>
      api<SeriesBatch[]>(`/projects/${projectId}/generation-batches`),
    refetchInterval: (q) =>
      q.state.data?.some(
        (batch) =>
          batch.state === "running" ||
          batch.items.some((item) => item.state === "generating"),
      )
        ? 3000
        : false,
  });
  const book = useQuery({
    queryKey: ["script-book", projectId],
    queryFn: () => api<ScriptBook>(`/projects/${projectId}/screenplay-book`),
  });
  const batch = batches.data?.[0];
  const active = !!batch && ["running", "paused"].includes(batch.state);
  const signature = batch?.items
    .map((i) => `${i.episode_id}:${i.state}`)
    .join("|");
  useEffect(() => {
    void book.refetch();
    void client.invalidateQueries({ queryKey: ["overview", projectId] });
    void client.invalidateQueries({ queryKey: ["project-summaries"] });
  }, [signature]);
  const ready =
    book.data?.episodes.filter((e) => e.current_script_id).length ?? 0;
  async function action(kind: string) {
    if (!batch) return;
    setBusy(true);
    setError("");
    try {
      await api(
        `/projects/${projectId}/generation-batches/${batch.id}/${kind}`,
        { method: "POST", body: {} },
      );
      await batches.refetch();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="series-reader">
      <div className="product-toolbar">
        <div className="section-intro">
          <h2>整部剧本</h2>
          <p>
            已生成 {ready} / {book.data?.episodes.length ?? "—"} 集 ·
            展开单集阅读
          </p>
        </div>
        <div className="heading-actions">
          <Button variant="outline" asChild>
            <Link to={`/projects/${projectId}/import`}>
              <Upload size={15} />
              继续导入
            </Link>
          </Button>
          <Button variant="outline" asChild>
            <Link to={`/projects/${projectId}/export`}>
              <Download size={15} />
              导出中心
            </Link>
          </Button>
          {!active && (
            <Button
              disabled={
                !book.data?.episodes.some(
                  (episode) => !episode.current_script_id,
                ) || busy
              }
              onClick={() => setConfirm(true)}
            >
              <Play size={15} />
              生成缺失剧本
            </Button>
          )}
        </div>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <ErrorBanner
        error={book.error ?? batches.error}
        retry={() => {
          void book.refetch();
          void batches.refetch();
        }}
      />
      {batch && (
        <section className="product-card series-batch-status">
          <div>
            <strong>
              {batch.state === "running"
                ? "正在生成"
                : batch.state === "paused"
                  ? "后续生成已暂停"
                  : batch.state === "completed_with_errors"
                    ? "批次结束，部分失败"
                    : batch.state === "completed"
                      ? "批次已完成"
                      : "批次已取消"}
            </strong>
            <p>
              {
                batch.items.filter((i) =>
                  ["ready", "skipped"].includes(i.state),
                ).length
              }{" "}
              / {batch.items.length} 集已有结果
            </p>
          </div>
          <div className="heading-actions">
            {active && (
              <>
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() =>
                    void action(batch.state === "running" ? "pause" : "resume")
                  }
                >
                  {batch.state === "running" ? (
                    <Pause size={14} />
                  ) : (
                    <Play size={14} />
                  )}
                  {batch.state === "running" ? "暂停后续生成" : "继续生成"}
                </Button>
                <Button
                  variant="ghost"
                  disabled={busy}
                  onClick={() => void action("cancel")}
                >
                  <X size={14} />
                  取消批次
                </Button>
              </>
            )}
            {batch.state === "completed_with_errors" && (
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => void action("retry")}
              >
                <RotateCw size={14} />
                重试失败项
              </Button>
            )}
          </div>
        </section>
      )}
      {book.isPending ? (
        <Loading />
      ) : (
        <div className="series-episodes">
          {book.data?.episodes.map((e) => {
            const item = batch?.items.find(
                (i) => i.episode_id === e.episode_id,
              ),
              open = expanded.has(e.episode_id);
            return (
              <section
                className="product-card series-episode"
                key={e.episode_id}
              >
                <div className="series-episode-heading">
                  <button
                    aria-expanded={open}
                    onClick={() =>
                      setExpanded((previous) => {
                        const next = new Set(previous);
                        next.has(e.episode_id)
                          ? next.delete(e.episode_id)
                          : next.add(e.episode_id);
                        return next;
                      })
                    }
                  >
                    <ChevronDown
                      size={17}
                      style={{ transform: open ? "rotate(180deg)" : undefined }}
                    />
                    <span>
                      <strong>第 {e.episode_no} 集</strong>
                      {e.title && <small>{e.title}</small>}
                    </span>
                    <State
                      tone={
                        item?.state === "failed"
                          ? "warning"
                          : item?.state === "generating"
                            ? "working"
                            : e.current_script_id
                              ? "ready"
                              : "neutral"
                      }
                    >
                      {item
                        ? itemState(item.state)
                        : e.current_script_id
                          ? "当前稿就绪"
                          : "未生成"}
                    </State>
                  </button>
                  <Button variant="ghost" asChild>
                    <Link to={editorUrl(projectId, e.episode_id)}>
                      校对
                      <ArrowRight size={14} />
                    </Link>
                  </Button>
                </div>
                {item?.error && <p className="error">{item.error.message}</p>}
                {open && (
                  <EpisodeReading
                    id={e.episode_id}
                    number={e.episode_no}
                    projectId={projectId}
                    ready={!!e.current_script_id}
                    jobId={item?.job_id}
                    running={item?.state === "generating"}
                  />
                )}
              </section>
            );
          })}
        </div>
      )}
      {!book.isPending && !book.data?.episodes.length && (
        <div className="empty-state">
          <p>添加视频后，再确认生成剧本。</p>
        </div>
      )}
      {confirm && (
        <Dialog
          title="生成缺失剧本"
          description="只为尚无当前稿的剧集生成。上传和排序不会自动调用模型。"
          onClose={() => setConfirm(false)}
          busy={busy}
        >
          <div className="dialog-form">
            <label>
              生成方式
              <select
                value={quality}
                disabled={!!intent.current}
                onChange={(e) => setQuality(e.target.value)}
              >
                <option value="balanced">标准</option>
                <option value="fast">快速</option>
                <option value="accurate">精细</option>
              </select>
            </label>
            {error && <p className="error">{error}</p>}
            <div className="dialog-actions">
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => setConfirm(false)}
              >
                取消
              </Button>
              <Button
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  setError("");
                  try {
                    const request = intent.current ?? {
                      key: crypto.randomUUID(),
                      body: {
                        episode_ids: book.data!.episodes.map(
                          (e) => e.episode_id,
                        ),
                        quality,
                      },
                    };
                    intent.current = request;
                    await api(`/projects/${projectId}/generation-batches`, {
                      method: "POST",
                      key: request.key,
                      body: request.body,
                    });
                    intent.current = null;
                    setConfirm(false);
                    await batches.refetch();
                  } catch (e) {
                    setError((e as Error).message);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {busy ? <LoaderCircle className="spinning" size={15} /> : null}
                确认生成
              </Button>
            </div>
          </div>
        </Dialog>
      )}
    </section>
  );
}
