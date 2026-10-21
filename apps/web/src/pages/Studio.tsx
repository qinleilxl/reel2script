import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  Download,
  FileText,
  Film,
  Pause,
  Redo2,
  RefreshCw,
  Search,
  Undo2,
  Users,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { GenerationPreview } from "../components/GenerationPreview";
import { SegmentEditor, type SaveState } from "../components/SegmentEditor";
import { DialogueList } from "../components/studio/DialogueList";
import { Timeline, type Thumbnails } from "../components/studio/Timeline";
import { Button } from "../components/ui/button";
import { Dialog } from "../components/ui/dialog";
import { useGenerationPreview } from "../hooks/useGenerationPreview";
import { useScriptSync } from "../hooks/useScriptSync";
import { api } from "../lib/api/client";
import {
  editorUrl,
  readPreferences,
  useOverview,
  useRoles,
  type EpisodeSummary,
  type Paged,
} from "../lib/product";
import { rememberEpisode } from "../lib/recent";
import { subtitleTextDifferences } from "../lib/subtitle-text";
import type { Job, Screenplay, Script, Segment } from "../lib/types";
import { stageNames, terminal, timecode } from "../lib/types";
import { Loading, State } from "./product/shared";
export function Studio() {
  const { episodeId = "", projectId = "" } = useParams();
  return (
    <StudioEpisode
      key={episodeId}
      projectId={projectId}
      episodeId={episodeId}
    />
  );
}
function StudioEpisode({
  projectId,
  episodeId,
}: {
  projectId: string;
  episodeId: string;
}) {
  const client = useQueryClient(),
    navigate = useNavigate();
  const [params] = useSearchParams();
  const [selected, setSelected] = useState<string | null>(null),
    [search, setSearch] = useState(""),
    [roleFilter, setRoleFilter] = useState(params.get("character") ?? ""),
    [stateFilter, setStateFilter] = useState(""),
    [view, setView] = useState<"edit" | "read">("edit"),
    [clock, setClock] = useState(0),
    [mobileTab, setMobileTab] = useState("script"),
    [narrow, setNarrow] = useState(window.innerWidth < 1280),
    [drawer, setDrawer] = useState(false),
    [saveState, setSaveState] = useState<SaveState>("saved"),
    [error, setError] = useState(""),
    [regen, setRegen] = useState(false),
    [regenRange, setRegenRange] = useState<{
      start_ms: number;
      end_ms: number;
    } | null>(null),
    [busy, setBusy] = useState(false),
    [deleting, setDeleting] = useState(false),
    [follow, setFollow] = useState(true),
    [followPaused, setFollowPaused] = useState(false),
    [showLive, setShowLive] = useState(true),
    [showRecord, setShowRecord] = useState(!!params.get("job")),
    [undoSize, setUndoSize] = useState(0),
    [redoSize, setRedoSize] = useState(0),
    [editorEpoch, setEditorEpoch] = useState(0);
  const flush = useRef<(() => Promise<boolean>) | null>(null),
    undo = useRef<Script[]>([]),
    redo = useRef<Script[]>([]),
    scriptRef = useRef<Script | undefined>(undefined),
    position = useRef(0);
  const overview = useOverview(projectId),
    roles = useRoles(projectId);
  const episodes = useQuery({
    queryKey: ["studio-episodes", projectId],
    queryFn: () =>
      api<Paged<EpisodeSummary>>(
        `/projects/${projectId}/episode-summaries?page_size=200`,
      ),
    refetchInterval: (q) =>
      q.state.data?.items.some(
        (e) => e.edit_locked || e.status_tone === "working",
      )
        ? 5000
        : false,
  });
  const episode = episodes.data?.items.find((e) => e.id === episodeId),
    episodeIndex =
      episodes.data?.items.findIndex((e) => e.id === episodeId) ?? -1;
  const jobs = useQuery({
    queryKey: ["jobs", episodeId],
    queryFn: () => api<Job[]>(`/episodes/${episodeId}/jobs`),
    refetchInterval: (q) =>
      q.state.data?.some((j) => !terminal(j.state)) ? 3000 : false,
  });
  const modelJobs =
    jobs.data?.filter((j) => j.kind === "analyze" || j.kind === "range") ?? [];
  const running = modelJobs.some((j) => !terminal(j.state));
  const jobId =
    modelJobs.find((j) => !terminal(j.state))?.job_id ??
    params.get("job") ??
    modelJobs[0]?.job_id;
  const scriptQuery = useQuery({
    queryKey: ["script", episodeId],
    queryFn: () => api<Script>(`/episodes/${episodeId}/current-script`),
    enabled: !!episode?.current_script_id,
  });
  const script = scriptQuery.data;
  scriptRef.current = script;
  const screenplay = useQuery({
    queryKey: ["screenplay", episodeId, script?.revision],
    queryFn: () => api<Screenplay>(`/episodes/${episodeId}/screenplay`),
    enabled: !!script && view === "read",
  });
  const playback = useQuery({
    queryKey: ["playback", episodeId],
    queryFn: () =>
      api<{ url: string; refresh_after_ms: number; duration_ms: number }>(
        `/episodes/${episodeId}/playback`,
      ),
    enabled: !!episode?.duration_ms,
    refetchInterval: (q) => q.state.data?.refresh_after_ms ?? false,
  });
  const thumbnails = useQuery({
    queryKey: ["thumbnails", episodeId],
    queryFn: () => api<Thumbnails>(`/episodes/${episodeId}/thumbnails`),
    enabled: !!episode?.duration_ms,
    refetchInterval: (q) =>
      q.state.data?.state === "preparing" ? 2000 : false,
  });
  const thumbRequested = useRef(false);
  useEffect(() => {
    if (thumbnails.data?.state !== "missing" || thumbRequested.current) return;
    thumbRequested.current = true;
    void api(`/episodes/${episodeId}/thumbnails`, { method: "POST", body: {} })
      .then(() => thumbnails.refetch())
      .catch(() => {
        thumbRequested.current = false;
      });
  }, [thumbnails.data?.state, episodeId]);
  const refresh = useCallback(() => {
    void client.invalidateQueries({ queryKey: ["script", episodeId] });
    void client.invalidateQueries({ queryKey: ["studio-episodes", projectId] });
    void client.invalidateQueries({ queryKey: ["overview", projectId] });
    void client.invalidateQueries({ queryKey: ["project-summaries"] });
  }, [client, episodeId, projectId]);
  const preview = useGenerationPreview(jobId, running, refresh);
  const live =
    showLive &&
    !!jobId &&
    (running || !script || showRecord) &&
    !!preview.snapshot?.preview;
  const timed = useMemo(
    () =>
      live
        ? (preview.snapshot?.preview?.segments ?? [])
            .filter(
              (s) =>
                s.id &&
                Number.isInteger(s.start_ms) &&
                Number.isInteger(s.end_ms) &&
                s.start_ms! < s.end_ms!,
            )
            .map((s) => ({
              id: s.id!,
              start_ms: s.start_ms!,
              end_ms: s.end_ms!,
            }))
        : (script?.segments ?? []),
    [live, preview.snapshot?.preview, script],
  );
  const sync = useScriptSync(timed, episodeId);
  const changed = useCallback(
    (result: Script, before: Script) => {
      undo.current.push(before);
      if (undo.current.length > 50) undo.current.shift();
      redo.current = [];
      setUndoSize(undo.current.length);
      setRedoSize(0);
      scriptRef.current = result;
      client.setQueryData(["script", episodeId], result);
      if (result.segments.length !== before.segments.length)
        setEditorEpoch((n) => n + 1);
      setSaveState("saved");
      void client.invalidateQueries({ queryKey: ["screenplay", episodeId] });
      void client.invalidateQueries({ queryKey: ["overview", projectId] });
    },
    [client, episodeId, projectId],
  );
  const safe = async (action: () => void) => {
    if (flush.current && !(await flush.current())) {
      setError("修改未能保存，请处理右侧错误后再继续。");
      return false;
    }
    action();
    return true;
  };
  const select = async (s: Segment) => {
    if (s.id === selected) {
      sync.seekTo(s);
      setDrawer(true);
      return;
    }
    await safe(() => {
      setSelected(s.id);
      sync.seekTo(s);
      setDrawer(true);
    });
  };
  const chosen =
    script?.segments.find((s) => s.id === selected) ?? script?.segments[0];
  const ordered = useMemo(
    () =>
      script
        ? [...script.segments].sort(
            (a, b) => a.start_ms - b.start_ms || a.end_ms - b.end_ms,
          )
        : [],
    [script],
  );
  const currentIndex = ordered.findIndex((s) => s.id === chosen?.id);
  const next = ordered[currentIndex + 1];
  const textDifferenceIds = useMemo(() => {
    const evidence = new Map(
      (script?.evidence ?? []).map((item) => [item.id, item]),
    );
    return new Set(
      ordered
        .filter(
          (segment) =>
            subtitleTextDifferences(
              segment,
              segment.evidence_ids.flatMap((id) => {
                const item = evidence.get(id);
                return item ? [item] : [];
              }),
            ).length > 0,
        )
        .map((segment) => segment.id),
    );
  }, [ordered, script?.evidence]);
  const pendingIds = useMemo(
    () =>
      new Set(
        ordered
          .filter(
            (s) =>
              ["dialogue", "action", "narration"].includes(s.type) &&
              s.verification.status !== "human_verified" &&
              ((s.type === "dialogue" &&
                (!s.character_id || s.delivery === "unknown")) ||
                s.verification.requires_human_review),
          )
          .map((s) => s.id),
      ),
    [ordered],
  );
  const rows = useMemo(
    () =>
      ordered.filter(
        (s) =>
          ["dialogue", "action", "narration"].includes(s.type) &&
          s.text.includes(search) &&
          (!roleFilter || s.character_id === roleFilter) &&
          (!stateFilter ||
            (stateFilter === "text_difference"
              ? textDifferenceIds.has(s.id)
              : stateFilter === "confirmed"
                ? s.verification.status === "human_verified"
                : pendingIds.has(s.id))),
      ),
    [ordered, search, roleFilter, stateFilter, textDifferenceIds, pendingIds],
  );
  useEffect(() => {
    const me = client.getQueryData<{ id: string }>(["me"]);
    if (me) {
      rememberEpisode(me.id, projectId, episodeId);
      setFollow(readPreferences(me.id).follow);
    }
    const resize = () => setNarrow(window.innerWidth < 1280);
    window.addEventListener("resize", resize);
    return () => window.removeEventListener("resize", resize);
  }, [client, projectId, episodeId]);
  useEffect(() => {
    if (saveState === "saved") return;
    const unload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    const click = (event: MouseEvent) => {
      const a = (event.target as Element)?.closest<HTMLAnchorElement>(
        "a[href]",
      );
      if (
        !a ||
        a.target === "_blank" ||
        a.hasAttribute("download") ||
        event.metaKey ||
        event.ctrlKey
      )
        return;
      const url = new URL(a.href, location.href);
      if (url.origin !== location.origin || url.pathname === location.pathname)
        return;
      event.preventDefault();
      event.stopPropagation();
      void safe(() => navigate(url.pathname + url.search + url.hash));
    };
    window.addEventListener("beforeunload", unload);
    document.addEventListener("click", click, true);
    return () => {
      window.removeEventListener("beforeunload", unload);
      document.removeEventListener("click", click, true);
    };
  }, [saveState, navigate]);
  async function restore(direction: "undo" | "redo") {
    if (!(await safe(() => {}))) return;
    const source = direction === "undo" ? undo : redo,
      destination = direction === "undo" ? redo : undo;
    const target = source.current.at(-1),
      current = scriptRef.current;
    if (!target || !current || running) return;
    try {
      const result = await api<Script>(
        `/episodes/${episodeId}/current-script`,
        {
          method: "PATCH",
          body: {
            expected_revision: current.revision,
            segments: target.segments,
            scenes: target.scenes,
            review_issues: target.review_issues,
          },
        },
      );
      source.current.pop();
      destination.current.push(current);
      client.setQueryData(["script", episodeId], result);
      setUndoSize(undo.current.length);
      setRedoSize(redo.current.length);
      setEditorEpoch((n) => n + 1);
      setSaveState("saved");
    } catch (e) {
      setError((e as Error).message);
    }
  }
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        void flush.current?.();
        return;
      }
      if (
        (e.target as Element)?.closest(
          "input,textarea,select,[contenteditable]",
        )
      )
        return;
      if (e.code === "Space") {
        if (
          (e.target as Element)?.closest(
            "button,a,summary,video,[role='button'],dialog",
          )
        )
          return;
        e.preventDefault();
        if (sync.video?.paused) void sync.video.play();
        else sync.video?.pause();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        void restore(e.shiftKey ? "redo" : "undo");
      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if ((e.target as Element)?.closest("dialog,summary")) return;
        const target = ordered[currentIndex + (e.key === "ArrowDown" ? 1 : -1)];
        if (target) {
          e.preventDefault();
          void select(target);
        }
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [sync.video, ordered, currentIndex, running]);
  const seek = (ms: number) =>
    sync.seekTo({ id: `seek-${ms}`, start_ms: ms, end_ms: ms + 1 });
  const editLocked = running || !!episode?.edit_locked;
  const editor =
    script && chosen ? (
      <SegmentEditor
        key={`${chosen.id}:${editorEpoch}`}
        script={script}
        segment={chosen}
        roles={roles.data?.items ?? []}
        clock={clock}
        disabled={editLocked}
        onChanged={changed}
        onSeek={seek}
        onSaveState={setSaveState}
        saveActionRef={flush}
        onPrevious={() => {
          if (ordered[currentIndex - 1]) void select(ordered[currentIndex - 1]);
        }}
        onNext={() => {
          if (next) void select(next);
        }}
        onMerge={
          next &&
          next.type === "dialogue" &&
          chosen.type === "dialogue" &&
          next.character_id &&
          next.character_id === chosen.character_id &&
          next.delivery === chosen.delivery &&
          chosen.delivery !== "unknown" &&
          next.scene_id === chosen.scene_id
            ? async () => {
                try {
                  const current = scriptRef.current!;
                  const result = await api<Script>(
                    `/episodes/${episodeId}/segment-merges`,
                    {
                      method: "POST",
                      body: {
                        expected_revision: current.revision,
                        segment_ids: [chosen.id, next.id],
                      },
                    },
                  );
                  changed(result, current);
                } catch (e) {
                  setError((e as Error).message);
                }
              }
            : undefined
        }
        onDelete={() => setDeleting(true)}
        onRegenerate={async () => {
          if (!(await safe(() => {}))) return;
          try {
            const target = scriptRef.current!.segments.find(
              (item) => item.id === chosen.id,
            )!;
            const range = await api<{ start_ms: number; end_ms: number }>(
              `/episodes/${episodeId}/regeneration-range-preview`,
              {
                method: "POST",
                body: {
                  start_ms: target.start_ms,
                  end_ms: target.end_ms,
                  expected_revision: scriptRef.current!.revision,
                },
              },
            );
            setRegenRange({ start_ms: range.start_ms, end_ms: range.end_ms });
            setRegen(true);
          } catch (reason) {
            setError((reason as Error).message);
          }
        }}
      />
    ) : (
      <div className="empty-state">
        <FileText size={28} />
        <p>选择条目进行校对</p>
      </div>
    );
  return (
    <main
      className={`studio-page studio-three ${mobileTab === "video" ? "show-mobile-video" : ""}`}
    >
      <div className="product-breadcrumb">
        <Link to="/projects">我的短剧</Link>
        <span>/</span>
        <Link to={`/projects/${projectId}`}>
          {overview.data?.project.name ?? "项目"}
        </Link>
        <span>/</span>
        <span>校对工作台</span>
      </div>
      <div className="product-heading">
        <div>
          <h1>
            第 {episode?.episode_no ?? "—"} 集
            {episode?.title ? ` · ${episode.title}` : ""}
          </h1>
          <p>
            {overview.data?.project.name ?? "读取项目中"} ·
            对照原片修订人物、对白与时间
          </p>
        </div>
        <div className="studio-heading-actions">
          <Button variant="outline" asChild>
            <Link to={`/projects/${projectId}/export?episodes=${episodeId}`}>
              <Download size={15} />
              导出本集
            </Link>
          </Button>
          <div>
            <Button
              variant="outline"
              disabled={episodeIndex <= 0}
              onClick={() => {
                const prev = episodes.data?.items[episodeIndex - 1];
                if (prev)
                  void safe(() => navigate(editorUrl(projectId, prev.id)));
              }}
            >
              <ChevronLeft size={14} />
              上一集
            </Button>
            <Button
              variant="outline"
              disabled={
                episodeIndex < 0 ||
                episodeIndex >= (episodes.data?.items.length ?? 0) - 1
              }
              onClick={() => {
                const next = episodes.data?.items[episodeIndex + 1];
                if (next)
                  void safe(() => navigate(editorUrl(projectId, next.id)));
              }}
            >
              下一集
              <ChevronRight size={14} />
            </Button>
          </div>
        </div>
      </div>
      <nav className="project-tabs" aria-label="项目导航">
        {[
          ["", "概览"],
          ["/episodes", "剧集"],
          ["/characters", "角色库"],
          ["/export", "导出"],
          ["/settings", "项目设置"],
        ].map(([path, label]) => (
          <Link
            className={path === "/episodes" ? "active" : ""}
            key={path}
            to={`/projects/${projectId}${path}`}
          >
            {label}
          </Link>
        ))}
      </nav>
      {(error || sync.error || scriptQuery.error) && (
        <p className="error studio-alert" role="alert">
          {error || sync.error || scriptQuery.error?.message}
          <button aria-label="关闭错误" onClick={() => setError("")}>
            <X size={14} />
          </button>
        </p>
      )}
      <div className="studio-mobile-switch">
        <button
          className={mobileTab === "script" ? "active" : ""}
          onClick={() => setMobileTab("script")}
        >
          剧本校对
        </button>
        <button
          className={mobileTab === "video" ? "active" : ""}
          onClick={() => setMobileTab("video")}
        >
          视频预览
        </button>
      </div>
      <div className="studio-three-grid">
        <aside className="studio-video-column">
          <section className="studio-video-card product-card">
            {playback.data ? (
              <video
                ref={sync.videoRef}
                src={playback.data.url}
                controls
                preload="metadata"
                playsInline
                onTimeUpdate={(e) => {
                  position.current = Math.round(
                    e.currentTarget.currentTime * 1000,
                  );
                  setClock(position.current);
                }}
                onLoadedMetadata={(e) => {
                  if (position.current > 0)
                    e.currentTarget.currentTime = position.current / 1000;
                }}
              />
            ) : (
              <div className="studio-video-empty">
                <Film size={35} />
                <p>{playback.error?.message ?? "视频准备完成后可播放"}</p>
              </div>
            )}
          </section>
          <div
            className="studio-video-meta"
            role="region"
            aria-label="本集资料与操作"
            tabIndex={0}
          >
            <section className="product-card episode-facts">
              <h2>本集信息</h2>
              <dl>
                <div>
                  <dt>所属项目</dt>
                  <dd>
                    <Link to={`/projects/${projectId}`}>
                      {overview.data?.project.name ?? "—"}
                    </Link>
                  </dd>
                </div>
                <div>
                  <dt>时长</dt>
                  <dd>
                    {episode?.duration_ms
                      ? timecode(episode.duration_ms).slice(0, 5)
                      : "—"}
                  </dd>
                </div>
                <div>
                  <dt>状态</dt>
                  <dd>
                    {episode && (
                      <State tone={episode.status_tone}>
                        {episode.status_label}
                      </State>
                    )}
                  </dd>
                </div>
              </dl>
              <Link
                className="role-library-link"
                to={`/projects/${projectId}/characters`}
              >
                <Users size={20} />
                <span>
                  项目角色库<small>统一人物与跨集引用</small>
                </span>
                <ChevronRight size={15} />
              </Link>
            </section>
            <section className="product-card studio-job-tools">
              {episode?.latest_generation?.error && (
                <p className="warning-text">
                  最近生成失败：{episode.latest_generation.error.message}
                </p>
              )}
              {!editLocked && episode?.duration_ms && script && (
                <details className="studio-more-actions">
                  <summary>更多操作</summary>
                  <Button
                    variant="outline"
                    onClick={() => {
                      setRegenRange(null);
                      setRegen(true);
                    }}
                  >
                    <RefreshCw size={14} />
                    重新生成本集
                  </Button>
                </details>
              )}
              {!editLocked &&
                episode?.duration_ms &&
                !episode.current_script_id && (
                  <Button
                    variant="outline"
                    onClick={() => {
                      setRegenRange(null);
                      setRegen(true);
                    }}
                  >
                    <RefreshCw size={14} />
                    生成本集剧本
                  </Button>
                )}
              {running && (
                <Button
                  variant="outline"
                  onClick={async () => {
                    try {
                      await api(`/jobs/${jobId}/cancel`, {
                        method: "POST",
                        body: {},
                      });
                      void jobs.refetch();
                    } catch (e) {
                      setError((e as Error).message);
                    }
                  }}
                >
                  <Pause size={14} />
                  停止本次生成
                </Button>
              )}
              <Link
                className="text-link"
                to={`/projects/${projectId}/activity`}
              >
                查看任务记录
                <ArrowRight size={13} />
              </Link>
              {preview.snapshot && (
                <details>
                  <summary>当前任务详情</summary>
                  <p>
                    {stageNames[
                      preview.snapshot.stage?.split(":")[0] ??
                        preview.snapshot.state
                    ] ?? preview.snapshot.state}
                  </p>
                  {preview.snapshot.error && (
                    <p className="error">{preview.snapshot.error.message}</p>
                  )}
                  <small>任务 {jobId}</small>
                </details>
              )}
            </section>
          </div>
        </aside>
        <div className="studio-center-column">
          {episode?.duration_ms && (
            <Timeline
              data={thumbnails.data}
              duration={episode.duration_ms}
              clock={clock}
              segments={script?.segments ?? []}
              onSeek={seek}
            />
          )}
          <section className="studio-dialogue-card product-card">
            <div className="card-heading">
              <h2>
                {live ? "生成正文" : "剧本校对"}
                <small>
                  {script
                    ? ` ${script.segments.filter((s) => s.type === "dialogue").length} 句对白`
                    : ""}
                </small>
              </h2>
              <div className="studio-view-actions">
                {script && (
                  <>
                    <button
                      aria-label="撤销本次操作"
                      disabled={!undoSize || editLocked}
                      onClick={() => void restore("undo")}
                    >
                      <Undo2 size={16} />
                    </button>
                    <button
                      aria-label="重做本次操作"
                      disabled={!redoSize || editLocked}
                      onClick={() => void restore("redo")}
                    >
                      <Redo2 size={16} />
                    </button>
                  </>
                )}
                <span
                  className={`save-indicator ${saveState === "error" ? "error" : ""}`}
                >
                  {
                    {
                      saved: "已保存",
                      saving: "保存中…",
                      dirty: "待保存",
                      error: "保存失败",
                      invalid: "输入待完善",
                    }[saveState]
                  }
                </span>
              </div>
            </div>
            {script && (
              <div className="studio-view-switch">
                <div className="segmented-control">
                  <button
                    className={view === "edit" ? "active" : ""}
                    onClick={() =>
                      void safe(() => {
                        setView("edit");
                        setShowLive(false);
                        setShowRecord(false);
                      })
                    }
                  >
                    校对
                  </button>
                  <button
                    className={view === "read" ? "active" : ""}
                    onClick={() =>
                      void safe(() => {
                        setView("read");
                        setShowLive(false);
                        setShowRecord(false);
                      })
                    }
                  >
                    剧本阅读
                  </button>
                </div>
                {preview.snapshot?.preview && (
                  <button
                    className="text-link"
                    onClick={() =>
                      void safe(() => {
                        setShowLive(!live);
                        setShowRecord(!live && !running);
                      })
                    }
                  >
                    {live
                      ? "返回当前稿"
                      : running
                        ? "查看生成预览"
                        : "查看生成记录"}
                  </button>
                )}
              </div>
            )}
            {live ? (
              <GenerationPreview
                snapshot={preview.snapshot}
                connection={preview.connection}
                episodeNo={episode?.episode_no ?? 1}
                onSeek={(s) => sync.seekTo(s)}
                activeIds={sync.activeIds}
              />
            ) : script ? (
              view === "read" ? (
                <article className="studio-reading">
                  {screenplay.isPending ? (
                    <Loading />
                  ) : (
                    <div className="preview-prose">
                      {screenplay.data?.text ?? screenplay.error?.message}
                    </div>
                  )}
                </article>
              ) : (
                <>
                  <div className="dialogue-filters">
                    <label className="search-input">
                      <Search size={15} />
                      <input
                        aria-label="搜索台词内容"
                        value={search}
                        placeholder="搜索台词内容"
                        onChange={(e) => setSearch(e.target.value)}
                      />
                    </label>
                    <select
                      aria-label="按角色筛选"
                      value={roleFilter}
                      onChange={(e) => setRoleFilter(e.target.value)}
                    >
                      <option value="">全部角色</option>
                      {(roles.data?.items ?? script.characters).map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                    <select
                      aria-label="按处理状态筛选"
                      value={stateFilter}
                      onChange={(e) => setStateFilter(e.target.value)}
                    >
                      <option value="">全部状态</option>
                      <option value="pending">待确认</option>
                      <option value="confirmed">人工确认</option>
                      <option value="text_difference">字幕用字差异</option>
                    </select>
                  </div>
                  <div className="dialogue-review-summary">
                    <button
                      className="pending-filter-shortcut"
                      aria-pressed={stateFilter === "pending"}
                      onClick={() =>
                        setStateFilter(
                          stateFilter === "pending" ? "" : "pending",
                        )
                      }
                    >
                      待确认 {pendingIds.size} 条
                    </button>
                    {(search || roleFilter || stateFilter) && (
                      <p className="filter-count">
                        已显示 {rows.length} / {ordered.length} 条
                      </p>
                    )}
                  </div>
                  <DialogueList
                    rows={rows}
                    script={script}
                    textDifferenceIds={textDifferenceIds}
                    selected={chosen?.id ?? null}
                    active={sync.activeIds}
                    thumbnails={thumbnails.data}
                    onSelect={(s) => void select(s)}
                    follow={follow}
                    paused={followPaused || saveState !== "saved"}
                    onUserScroll={() => setFollowPaused(true)}
                    onResume={() => {
                      setFollow(true);
                      setFollowPaused(false);
                    }}
                  />
                </>
              )
            ) : episodes.isPending ||
              (scriptQuery.isPending && episode?.current_script_id) ? (
              <Loading />
            ) : (
              <div className="empty-state">
                <FileText size={32} />
                <h2>尚无当前剧本</h2>
                <p>
                  {episode?.latest_generation?.error?.message ??
                    "视频准备完成后，点击生成本集剧本。"}
                </p>
                {!episode?.source_media_asset_id && (
                  <Button asChild>
                    <Link to={`/projects/${projectId}/import`}>添加视频</Link>
                  </Button>
                )}
              </div>
            )}
          </section>
          {script && !editLocked && (
            <div className="studio-completion">
              <span>
                本集校对完成是工作标记，不会把所有条目自动改为人工确认。
              </span>
              <Button
                variant={episode?.review_completed_at ? "outline" : "default"}
                onClick={async () => {
                  if (!(await safe(() => {}))) return;
                  try {
                    await api(`/episodes/${episodeId}/review-completion`, {
                      method: "POST",
                      body: {
                        expected_revision: scriptRef.current!.revision,
                        completed: !episode?.review_completed_at,
                      },
                    });
                    refresh();
                  } catch (e) {
                    setError((e as Error).message);
                  }
                }}
              >
                <Check size={15} />
                {episode?.review_completed_at
                  ? "取消完成标记"
                  : "标记本集校对完成"}
              </Button>
            </div>
          )}
        </div>
        {!narrow && view === "edit" && !live && (
          <aside className="studio-editor-column product-card">{editor}</aside>
        )}
      </div>
      {narrow && drawer && script && chosen && !live && (
        <Dialog
          title="当前条目详情"
          onClose={() => void safe(() => setDrawer(false))}
          busy={saveState === "saving"}
          className="editor-drawer"
        >
          {editor}
        </Dialog>
      )}
      {regen && (
        <Dialog
          title={
            regenRange
              ? "重新生成选定区间"
              : script
                ? "重新生成本集剧本"
                : "生成本集剧本"
          }
          description={
            regenRange
              ? `${timecode(regenRange.start_ms)} 至 ${timecode(regenRange.end_ms)}，共 ${ordered.filter((s) => s.start_ms < regenRange.end_ms && s.end_ms > regenRange.start_ms).length} 条相交内容。成功后直接替换该范围，包含手工修改。`
              : script
                ? "完成后将直接替换本集当前稿，包含手工修改。失败时现有当前稿仍可使用。"
                : "将按项目默认方式解析视频并整理剧本。"
          }
          onClose={() => setRegen(false)}
          busy={busy}
        >
          {error && <p className="error">{error}</p>}
          {regenRange && (
            <div className="regeneration-entries" aria-label="将替换的条目">
              {ordered
                .filter(
                  (s) =>
                    s.start_ms < regenRange.end_ms &&
                    s.end_ms > regenRange.start_ms,
                )
                .map((s) => (
                  <p key={s.id}>
                    <small>
                      {timecode(s.start_ms)}–{timecode(s.end_ms)}
                    </small>
                    <span>{s.text}</span>
                  </p>
                ))}
            </div>
          )}
          <div className="dialog-actions">
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => setRegen(false)}
            >
              取消
            </Button>
            <Button
              disabled={busy}
              onClick={async () => {
                if (!(await safe(() => {}))) return;
                setBusy(true);
                setError("");
                try {
                  await api(
                    `/episodes/${episodeId}/${regenRange ? "reanalyze-range" : "analyze"}`,
                    {
                      method: "POST",
                      body: regenRange
                        ? {
                            ...regenRange,
                            expected_revision: scriptRef.current!.revision,
                          }
                        : {
                            quality:
                              overview.data?.project.default_quality ??
                              "balanced",
                          },
                    },
                  );
                  setRegen(false);
                  setShowLive(true);
                  setShowRecord(false);
                  undo.current = [];
                  redo.current = [];
                  setUndoSize(0);
                  setRedoSize(0);
                  void jobs.refetch();
                  refresh();
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              确认生成
            </Button>
          </div>
        </Dialog>
      )}
      {deleting && script && chosen && (
        <Dialog
          title="删除当前条目？"
          description="条目将从当前稿移除，可在本次编辑会话中撤销；原始识读记录保留。"
          onClose={() => setDeleting(false)}
        >
          <div className="dialog-actions">
            <Button variant="outline" onClick={() => setDeleting(false)}>
              取消
            </Button>
            <Button
              onClick={async () => {
                if (!(await safe(() => {}))) return;
                try {
                  const current = scriptRef.current!;
                  const result = await api<Script>(
                    `/episodes/${episodeId}/segments/${chosen.id}`,
                    {
                      method: "DELETE",
                      body: { expected_revision: current.revision },
                    },
                  );
                  changed(result, current);
                  setSelected(result.segments[0]?.id ?? null);
                  setDeleting(false);
                } catch (e) {
                  setError((e as Error).message);
                }
              }}
            >
              删除条目
            </Button>
          </div>
        </Dialog>
      )}
    </main>
  );
}
