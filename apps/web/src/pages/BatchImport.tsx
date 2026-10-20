import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  ArrowDown,
  Check,
  FileVideo,
  GripVertical,
  LoaderCircle,
  Pause,
  Plus,
  RotateCw,
  Upload,
  X,
} from "lucide-react";
import { Button } from "../components/ui/button";
import { api, ApiError } from "../lib/api/client";
import {
  bytesLabel,
  fileIdentity,
  fileProblem,
  uploadVideo,
  type ImportOptions,
} from "../lib/upload";
import {
  appendFiles,
  inferredEpisode,
  runUploadQueue,
} from "../lib/batch-import";
import {
  associatedFiles,
  mergeManifest,
  moveRow,
  restoredWorkspace,
  serializeWorkspace,
  type ImportManifest,
  type ImportRow,
  type Workspace,
} from "../lib/import-workspace";
import type { Project } from "../lib/library";
import { ErrorBanner, PageHeading } from "./Library";
import { LinkImportPanel } from "../components/ImportPanel";
import { useOverview } from "../lib/product";

export function BatchImportPage({
  userId,
  singleFile = false,
}: {
  userId: string;
  singleFile?: boolean;
}) {
  const { projectId = "" } = useParams();
  return (
    <ImportWorkspace
      key={`${userId}:${projectId}:${singleFile}`}
      userId={userId}
      projectId={projectId}
      singleFile={singleFile}
    />
  );
}
function ImportWorkspace({
  userId,
  projectId,
  singleFile,
}: {
  userId: string;
  projectId: string;
  singleFile: boolean;
}) {
  const navigate = useNavigate(),
    client = useQueryClient();
  const overview = useOverview(projectId);
  const [importTab, setImportTab] = useState("file");
  const storageKey = `import-workspace:v2:${userId}:${projectId}`;
  const [initial] = useState(() => {
    try {
      return {
        fresh:
          !localStorage.getItem(storageKey) &&
          !localStorage.getItem(`batch-import:v1:${userId}:${projectId}`),
        draft: restoredWorkspace(
          localStorage.getItem(storageKey) ??
            localStorage.getItem(`batch-import:v1:${userId}:${projectId}`),
        ),
        error: "",
      };
    } catch {
      return {
        fresh: true,
        draft: restoredWorkspace(null),
        error:
          "本机草稿无法读取，可载入服务器素材列表后重新关联未完成的原文件。",
      };
    }
  });
  const [draft, setDraft] = useState<Workspace>(initial.draft),
    [error, setError] = useState(initial.error),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [conflict, setConflict] = useState(false),
    [storageError, setStorageError] = useState(""),
    [drop, setDrop] = useState(false),
    [dragId, setDragId] = useState<string | null>(null);
  const current = useRef(draft);
  current.current = draft;
  const initialized = useRef(false),
    controller = useRef<AbortController | null>(null),
    fileInput = useRef<HTMLInputElement>(null),
    dragStart = useRef<{ id: string; rows: ImportRow[]; y: number } | null>(
      null,
    );
  const qualityInitialized = useRef(!initial.fresh);
  useEffect(() => {
    if (qualityInitialized.current || !overview.data) return;
    qualityInitialized.current = true;
    commit({
      ...current.current,
      quality: overview.data.project.default_quality,
    });
  }, [overview.data]);
  const project = useQuery({
    queryKey: ["project", projectId],
    queryFn: () => api<Project>(`/projects/${projectId}`),
  });
  const manifest = useQuery({
    queryKey: ["import-manifest", projectId],
    queryFn: () =>
      api<ImportManifest>(`/projects/${projectId}/import-manifest`),
    refetchInterval: 3000,
  });
  const options = useQuery({
    queryKey: ["import-options", projectId],
    queryFn: () => api<ImportOptions>(`/projects/${projectId}/import-options`),
  });
  const ready = !!manifest.data && !!options.data && !!project.data;
  const frozen =
    busy ||
    !!draft.reservation ||
    !!draft.confirmation ||
    !!draft.legacyConfirmation ||
    !!draft.save;
  const rows = draft.rows;
  const imported = rows.filter((r) => r.state === "uploaded").length;
  const allUploaded = rows.length > 0 && imported === rows.length;
  const needsAssociation = rows.some(
    (r) => r.state !== "uploaded" && !r.file && r.lastModified > 0,
  );
  const generationLocked =
    !!manifest.data?.active_generation ||
    manifest.data?.active_batch?.state === "running";
  const hasNew = rows.some((r) => !r.episodeId);
  const quota =
    options.data && rows.length > options.data.max_episodes
      ? `共 ${rows.length} 集，超过当前项目 ${options.data.max_episodes} 集限额。`
      : "";
  const problems = rows.map((r) =>
    r.state !== "uploaded" && r.file && options.data
      ? fileProblem(r.file, options.data.max_file_bytes)
      : "",
  );
  const dirty =
    hasNew ||
    (!!manifest.data &&
      (rows.length !== manifest.data.episodes.length ||
        rows.some(
          (r, i) =>
            r.episodeId !== manifest.data!.episodes[i]?.id ||
            r.title !== manifest.data!.episodes[i]?.title ||
            manifest.data!.episodes[i]?.episode_no !== i + 1,
        )));
  const canUpload =
    ready &&
    !busy &&
    !draft.legacyConfirmation &&
    !storageError &&
    !quota &&
    !problems.some(Boolean) &&
    (!conflict || !!draft.reservation) &&
    rows.some((r) => r.state !== "uploaded" && r.file);
  function commit(next: Workspace) {
    try {
      localStorage.setItem(storageKey, serializeWorkspace(next));
    } catch {
      setStorageError("浏览器无法保存续传记录，请释放存储空间后重试。");
      controller.current?.abort();
      return false;
    }
    current.current = next;
    setDraft(next);
    return true;
  }
  useEffect(() => () => controller.current?.abort(), []);
  const recovering = useRef(false);
  useEffect(() => {
    const pending = current.current.legacyConfirmation;
    if (!pending || recovering.current) return;
    recovering.current = true;
    void api<{ status: string; result?: { manifest: ImportManifest } }>(
      `/projects/${projectId}/import-confirmations/${encodeURIComponent(pending.key)}`,
    )
      .then(async (result) => {
        if (result.status === "completed" && result.result) {
          const restored = result.result.manifest;
          commit({
            ...current.current,
            legacyConfirmation: undefined,
            baseToken: restored.order_token,
            rows: mergeManifest(current.current.rows, restored, true),
          });
          await invalidate();
          navigate(`/projects/${projectId}/scripts`);
        } else if (result.status === "not_submitted") {
          commit({ ...current.current, legacyConfirmation: undefined });
          setNotice("上次确认未提交，请核对顺序后重新点击确认生成。");
        }
      })
      .catch((reason) => {
        setError(
          `无法恢复上次确认结果：${(reason as Error).message}。刷新后重试。`,
        );
      });
  }, [projectId]);
  useEffect(() => {
    const timer = setTimeout(() => {
      try {
        localStorage.setItem(storageKey, serializeWorkspace(draft));
      } catch {
        setStorageError("浏览器无法保存续传记录，请释放存储空间后重试。");
        controller.current?.abort();
      }
    }, 200);
    return () => clearTimeout(timer);
  }, [draft, storageKey]);
  useEffect(() => {
    if (!manifest.data) return;
    const next = current.current;
    if (!initialized.current) {
      initialized.current = true;
      const merged = mergeManifest(next.rows, manifest.data);
      commit({
        ...next,
        rows: merged,
        baseToken: next.baseToken ?? manifest.data.order_token,
      });
      if (
        next.baseToken &&
        next.baseToken !== manifest.data.order_token &&
        !next.reservation &&
        !next.confirmation &&
        !next.save
      )
        setConflict(true);
    } else {
      if (
        next.baseToken !== manifest.data.order_token &&
        !next.reservation &&
        !next.confirmation &&
        !next.save
      )
        setConflict(true);
      const merged = mergeManifest(next.rows, manifest.data);
      if (
        JSON.stringify(merged.map(({ file: _f, ...r }) => r)) !==
        JSON.stringify(next.rows.map(({ file: _f, ...r }) => r))
      ) {
        current.current = { ...next, rows: merged };
        setDraft(current.current);
      }
    }
  }, [manifest.data]);
  useEffect(() => {
    if (!busy && !dirty) return;
    const leave = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", leave);
    return () => window.removeEventListener("beforeunload", leave);
  }, [busy, dirty]);
  async function invalidate() {
    await Promise.all([
      client.invalidateQueries({ queryKey: ["episodes", projectId] }),
      client.invalidateQueries({ queryKey: ["script-book", projectId] }),
      client.invalidateQueries({ queryKey: ["screenplay"] }),
      client.invalidateQueries({ queryKey: ["series-batches", projectId] }),
    ]);
  }
  function patch(id: string, patch: Partial<ImportRow>) {
    const next = {
      ...current.current,
      rows: current.current.rows.map((r) =>
        r.id === id ? { ...r, ...patch } : r,
      ),
    };
    if (patch.state !== undefined) {
      commit(next);
    } else {
      current.current = next;
      setDraft(next);
    }
  }
  function select(files: File[]) {
    if (busy || !ready) return;
    if (singleFile && files.length > 1) {
      setError("单集导入每次选择一个视频；多个文件请切换到批量导入。");
      return;
    }
    setError("");
    setNotice("");
    let next = associatedFiles(current.current.rows, files);
    let added = 0,
      matched = 0;
    for (const file of [...files].sort(
      (a, b) =>
        (inferredEpisode(a.name) ?? 1001) - (inferredEpisode(b.name) ?? 1001) ||
        a.name.localeCompare(b.name, "zh-CN", { numeric: true }),
    )) {
      const existing = next.find((r) => fileIdentity(r) === fileIdentity(file));
      if (existing) {
        if (existing.state !== "uploaded") matched++;
        continue;
      }
      if (draft.reservation || draft.confirmation || draft.save) continue;
      const number = inferredEpisode(file.name);
      const empty = next.find(
        (r) =>
          r.episodeId &&
          !r.file &&
          r.state !== "uploaded" &&
          manifest.data!.episodes.some(
            (e) =>
              e.id === r.episodeId &&
              e.episode_no === number &&
              !e.source_media_asset_id,
          ),
      );
      if (empty) {
        next = next.map((r) =>
          r.id === empty.id
            ? {
                ...r,
                file,
                name: file.name,
                size: file.size,
                lastModified: file.lastModified,
                state: "waiting",
                origin: "new",
              }
            : r,
        );
        added++;
        continue;
      }
      const created = appendFiles([], [file], []).rows[0];
      next.push({ ...created, origin: "new", episodeNo: next.length + 1 });
      added++;
    }
    commit({
      ...current.current,
      rows: next.map((r, i) => ({ ...r, episodeNo: i + 1 })),
    });
    setNotice(
      added
        ? `已添加 ${added} 个视频，已导入素材保留在同一列表。`
        : matched
          ? `已关联 ${matched} 个原文件，可继续上传。`
          : "未添加重复文件。",
    );
    if (fileInput.current) fileInput.current.value = "";
  }
  function reorder(id: string, target: string) {
    if (frozen || generationLocked) return;
    commit({
      ...current.current,
      rows: moveRow(current.current.rows, id, target),
    });
  }
  function pointerMove(event: React.PointerEvent) {
    if (!dragStart.current) return;
    if (Math.abs(event.clientY - dragStart.current.y) < 4 && !dragId) return;
    setDragId(dragStart.current.id);
    const element = document
      .elementFromPoint(event.clientX, event.clientY)
      ?.closest<HTMLElement>("[data-sort-id]");
    if (element?.dataset.sortId)
      reorder(dragStart.current.id, element.dataset.sortId);
    if (event.clientY < 110) window.scrollBy(0, -18);
    else if (event.clientY > innerHeight - 70) window.scrollBy(0, 18);
  }
  function finishDrag() {
    dragStart.current = null;
    setDragId(null);
  }
  async function upload(onlyId?: string) {
    if (!canUpload) return;
    const abort = new AbortController();
    controller.current = abort;
    setBusy(true);
    setError("");
    try {
      let next = current.current;
      const unreserved = next.rows.filter((r) => !r.episodeId);
      if (unreserved.length || next.reservation) {
        const reservation = next.reservation ?? {
          key: crypto.randomUUID(),
          body: {
            expected_token: next.baseToken!,
            items: unreserved.map((r) => ({
              client_id: r.id,
              title: r.title.trim(),
            })),
          },
        };
        next = { ...next, reservation };
        if (!commit(next)) throw new Error("续传记录未保存，尚未开始上传。");
        const result = await api<{
          created: { client_id: string; episode_id: string }[];
          manifest: ImportManifest;
        }>(`/projects/${projectId}/import-reservations`, {
          method: "POST",
          key: reservation.key,
          body: reservation.body,
        });
        await client.cancelQueries({
          queryKey: ["import-manifest", projectId],
        });
        const mapped = next.rows.map((r) => ({
          ...r,
          episodeId:
            r.episodeId ??
            result.created.find((e) => e.client_id === r.id)?.episode_id,
        }));
        next = {
          ...next,
          reservation: undefined,
          baseToken: result.manifest.order_token,
          rows: mergeManifest(mapped, result.manifest),
        };
        if (!commit(next))
          throw new Error("剧集已建立，请恢复本机存储后继续。");
        client.setQueryData(["import-manifest", projectId], result.manifest);
        setConflict(false);
      }
      await runUploadQueue(
        onlyId ? next.rows.filter((r) => r.id === onlyId) : next.rows,
        abort.signal,
        uploadVideo,
        patch,
      );
    } catch (e) {
      if (
        e instanceof ApiError &&
        [404, 409, 422].includes(e.status) &&
        e.code !== "IDEMPOTENCY_CONFLICT"
      ) {
        commit({ ...current.current, reservation: undefined });
        if (e.code === "ORDER_CONFLICT") setConflict(true);
      }
      setError((e as Error).message);
    } finally {
      setBusy(false);
      controller.current = null;
      await manifest.refetch();
      void invalidate();
    }
  }
  async function save(generate: boolean) {
    if (
      !ready ||
      busy ||
      draft.legacyConfirmation ||
      generationLocked ||
      storageError ||
      quota
    )
      return;
    setBusy(true);
    setError("");
    try {
      const next = current.current;
      const body = {
        expected_token: next.baseToken!,
        items: next.rows.map((r) => ({
          episode_id: r.episodeId!,
          title: r.title.trim(),
        })),
      };
      if (body.items.some((i) => !i.episode_id))
        throw new Error("请先上传新增视频，再确认顺序。");
      if (generate) {
        const pending = next.confirmation ?? {
          key: crypto.randomUUID(),
          body: { ...body, quality: next.quality },
        };
        if (!commit({ ...next, confirmation: pending }))
          throw new Error("确认记录无法保存，尚未开始生成。");
        const result = await api<{ manifest: ImportManifest }>(
          `/projects/${projectId}/import-confirmations`,
          { method: "POST", key: pending.key, body: pending.body },
        );
        await client.cancelQueries({
          queryKey: ["import-manifest", projectId],
        });
        commit({
          ...current.current,
          confirmation: undefined,
          baseToken: result.manifest.order_token,
          rows: mergeManifest(current.current.rows, result.manifest, true),
        });
        client.setQueryData(["import-manifest", projectId], result.manifest);
        await invalidate();
        navigate(`/projects/${projectId}/scripts`);
      } else {
        const pending = next.save ?? { key: crypto.randomUUID(), body };
        if (!commit({ ...next, save: pending }))
          throw new Error("排序记录无法保存。");
        const result = await api<ImportManifest>(
          `/projects/${projectId}/episode-order`,
          { method: "PATCH", key: pending.key, body: pending.body },
        );
        await client.cancelQueries({
          queryKey: ["import-manifest", projectId],
        });
        commit({
          ...current.current,
          save: undefined,
          baseToken: result.order_token,
          rows: mergeManifest(current.current.rows, result, true),
        });
        client.setQueryData(["import-manifest", projectId], result);
        setNotice("全部剧集顺序与标题已更新，现有剧本和人工修改保留。");
        setConflict(false);
        await invalidate();
      }
    } catch (e) {
      setError((e as Error).message);
      if (
        e instanceof ApiError &&
        [404, 409, 422].includes(e.status) &&
        e.code !== "IDEMPOTENCY_CONFLICT"
      ) {
        commit({
          ...current.current,
          confirmation: undefined,
          save: undefined,
        });
        if (e.code === "ORDER_CONFLICT") setConflict(true);
      }
    } finally {
      setBusy(false);
    }
  }
  async function latest() {
    const response = await manifest.refetch();
    if (response.data) {
      commit({
        ...current.current,
        rows: mergeManifest(current.current.rows, response.data, true),
        baseToken: response.data.order_token,
        reservation: undefined,
        confirmation: undefined,
        save: undefined,
      });
      setConflict(false);
      setError("");
      setNotice("已载入服务器顺序；未上传的原文件仍保留在列表末尾。");
    }
  }
  return (
    <main className="page-surface batch-page import-workspace">
      <Link className="back-link" to={`/projects/${projectId}`}>
        <ArrowLeft size={14} />
        返回项目
      </Link>
      <PageHeading
        eyebrow={project.data?.name ?? "项目素材"}
        title={singleFile ? "新增剧集" : "素材与剧集顺序"}
        description="新旧视频在同一列表管理。上传后调整顺序与标题，确认后开始生成。"
      >
        <Button
          variant="outline"
          disabled={!ready || busy || !!storageError}
          onClick={() => fileInput.current?.click()}
        >
          <Plus size={15} />
          {needsAssociation
            ? "关联原文件"
            : rows.length
              ? "继续导入"
              : "选择视频"}
        </Button>
      </PageHeading>
      <ErrorBanner
        error={project.error ?? manifest.error ?? options.error}
        retry={() => {
          void project.refetch();
          void manifest.refetch();
          void options.refetch();
        }}
      />
      <nav className="batch-workflow" aria-label="导入与生成流程">
        <span className={allUploaded ? "done" : "current"}>
          <i>{allUploaded ? <Check size={12} /> : "1"}</i>上传素材
        </span>
        <b />
        <span className={allUploaded ? "current" : ""}>
          <i>2</i>确认顺序
        </span>
        <b />
        <span>
          <i>3</i>批量生成
        </span>
      </nav>
      {generationLocked && (
        <div className="batch-warning" role="status">
          <p>
            已有生成任务。可继续上传；调整顺序前需暂停后续生成，并等待当前集完成。
          </p>
          {manifest.data?.active_batch?.state === "running" && (
            <Button
              variant="outline"
              disabled={busy}
              onClick={async () => {
                try {
                  await api(
                    `/projects/${projectId}/generation-batches/${manifest.data!.active_batch!.id}/pause`,
                    { method: "POST" },
                  );
                  await manifest.refetch();
                } catch (e) {
                  setError((e as Error).message);
                }
              }}
            >
              暂停后续生成
            </Button>
          )}
          <Link to={`/projects/${projectId}/scripts`}>查看生成进度</Link>
        </div>
      )}
      {conflict && (
        <div className="batch-warning" role="alert">
          其他窗口修改了素材列表。请载入最新顺序后再确认。
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => void latest()}
          >
            载入最新列表
          </Button>
        </div>
      )}
      <div className="unified-import-header">
        <div className="section-intro">
          <h2>{singleFile ? "新增剧集" : "添加视频"}</h2>
          <p>上传后在同一列表调整剧集顺序，再确认生成。</p>
          {singleFile && (
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => navigate(`/projects/${projectId}/import`)}
            >
              切换到批量导入
            </Button>
          )}
        </div>
        <div className="import-project-summary">
          <strong>{project.data?.name}</strong>
          <span>
            已创建 {manifest.data?.episodes.length ?? "—"} 集 ·{" "}
            {overview.data?.project.character_count ?? "—"} 个角色
          </span>
          <small>新生成内容会参考项目角色</small>
        </div>
      </div>
      <div className="segmented-control import-method-tabs">
        <button
          className={importTab === "file" ? "active" : ""}
          onClick={() => setImportTab("file")}
        >
          上传本地视频
        </button>
        <button
          className={importTab === "link" ? "active" : ""}
          disabled={frozen}
          onClick={() => setImportTab("link")}
        >
          从链接导入
        </button>
      </div>
      {importTab === "link" && manifest.data && (
        <LinkImportPanel
          projectId={projectId}
          token={manifest.data.order_token}
          onImported={(server) => {
            commit({
              ...current.current,
              rows: mergeManifest(current.current.rows, server),
              baseToken: server.order_token,
            });
            client.setQueryData(["import-manifest", projectId], server);
            setConflict(false);
            setImportTab("file");
            setNotice("视频导入任务已开始，准备完成后可确认生成。");
            void invalidate();
          }}
        />
      )}
      <section
        hidden={importTab !== "file"}
        className={`batch-drop ${rows.length ? "compact" : ""} ${drop ? "dragging" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDrop(true);
        }}
        onDragLeave={() => setDrop(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrop(false);
          select(Array.from(e.dataTransfer.files));
        }}
      >
        <FileVideo size={rows.length ? 24 : 34} />
        <div>
          <h2>
            {rows.length
              ? "继续添加分集，已有视频会保留"
              : singleFile
                ? "将一集视频拖到这里"
                : "将整部短剧的分集拖到这里"}
          </h2>
          <p>
            {options.data
              ? `支持 MP4、MOV、MKV、WebM，每个文件不超过 ${bytesLabel(options.data.max_file_bytes)}。`
              : "正在读取导入限额。"}
            {singleFile ? "每次选择一集视频。" : "支持一次多选。"}
          </p>
        </div>
        <Button
          disabled={!ready || busy || !!storageError}
          onClick={() => fileInput.current?.click()}
        >
          <Plus size={15} />
          {needsAssociation
            ? "重新选择原文件"
            : rows.length
              ? "继续导入"
              : singleFile
                ? "选择视频"
                : "选择多个视频"}
        </Button>
        <input
          ref={fileInput}
          type="file"
          multiple={!singleFile}
          hidden
          aria-label={singleFile ? "选择视频文件" : "选择多个视频文件"}
          accept=".mp4,.mov,.mkv,.webm"
          disabled={!ready || busy}
          onChange={(e) => select(Array.from(e.target.files ?? []))}
        />
      </section>
      {rows.length > 0 && (
        <section className="batch-list" aria-label="全部素材与剧集顺序">
          <header>
            <div>
              <h2>
                全部素材{" "}
                <span>
                  {rows.length} 集 · {imported} 已上传 ·{" "}
                  {rows.length - imported} 待上传
                </span>
              </h2>
              <p>
                拖动左侧手柄排序，也可用上下箭头。确认时从第 1
                集连续编号，并同步全部页面及新导出。
              </p>
            </div>
            {dirty && <span className="order-dirty">顺序或标题尚未确认</span>}
          </header>
          <div className="batch-column-head">
            <span>顺序 / 视频素材</span>
            <span>集数</span>
            <span>剧集标题</span>
            <span>素材状态</span>
          </div>
          {rows.map((row, index) => {
            const server = manifest.data?.episodes.find(
              (e) => e.id === row.episodeId,
            );
            const progress = row.size
              ? Math.min(100, Math.round((row.bytes / row.size) * 100))
              : 0;
            const preparationFailed =
              row.state === "uploaded" &&
              !server?.duration_ms &&
              ["failed", "blocked", "cancelled"].includes(server?.state ?? "");
            const status =
              row.state === "uploading"
                ? `上传中 ${progress}%`
                : row.state === "failed"
                  ? "上传失败"
                  : row.state === "paused"
                    ? "已暂停"
                    : row.state === "uploaded"
                      ? server?.current_script_id
                        ? "剧本已就绪"
                        : preparationFailed
                          ? "准备失败"
                          : server?.duration_ms
                            ? "已导入 · 可生成"
                            : "已上传 · 准备中"
                      : row.file
                        ? "新增 · 待上传"
                        : "待关联原文件";
            return (
              <article
                className={`batch-row state-${row.state} origin-${row.origin} ${dragId === row.id ? "is-sorting" : ""}`}
                key={row.id}
                data-sort-id={row.id}
                data-file={row.name}
              >
                <div className="batch-file">
                  <div className="sort-controls">
                    <button
                      className="sort-handle"
                      aria-label={`拖动第 ${index + 1} 集排序`}
                      disabled={frozen || generationLocked}
                      onPointerDown={(e) => {
                        e.preventDefault();
                        e.currentTarget.setPointerCapture(e.pointerId);
                        dragStart.current = {
                          id: row.id,
                          rows: current.current.rows,
                          y: e.clientY,
                        };
                      }}
                      onPointerMove={pointerMove}
                      onPointerUp={finishDrag}
                      onPointerCancel={finishDrag}
                      onKeyDown={(e) => {
                        if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                          e.preventDefault();
                          const target =
                            rows[index + (e.key === "ArrowUp" ? -1 : 1)];
                          if (target) reorder(row.id, target.id);
                        }
                        if (e.key === "Escape" && dragStart.current) {
                          commit({
                            ...current.current,
                            rows: dragStart.current.rows,
                          });
                          finishDrag();
                        }
                      }}
                    >
                      <GripVertical size={17} />
                    </button>
                    <button
                      aria-label={`第 ${index + 1} 集上移`}
                      disabled={frozen || generationLocked || index === 0}
                      onClick={() => reorder(row.id, rows[index - 1].id)}
                    >
                      <ArrowUp size={11} />
                    </button>
                    <button
                      aria-label={`第 ${index + 1} 集下移`}
                      disabled={
                        frozen || generationLocked || index === rows.length - 1
                      }
                      onClick={() => reorder(row.id, rows[index + 1].id)}
                    >
                      <ArrowDown size={11} />
                    </button>
                  </div>
                  <span className="batch-file-icon">
                    {row.state === "uploaded" ? (
                      <Check size={18} />
                    ) : (
                      <FileVideo size={20} />
                    )}
                  </span>
                  <div>
                    <strong title={row.name}>{row.name}</strong>
                    <small>
                      {row.size ? bytesLabel(row.size) : "已有项目素材"} ·{" "}
                      {row.origin === "new" ? "本次添加" : "已在项目中"}
                    </small>
                  </div>
                </div>
                <span className="import-episode-number">第 {index + 1} 集</span>
                <label className="batch-title">
                  <span className="batch-mobile-label">剧集标题</span>
                  <input
                    aria-label={`${row.name} 的标题`}
                    maxLength={200}
                    value={row.title}
                    disabled={frozen || generationLocked}
                    onChange={(e) =>
                      commit({
                        ...current.current,
                        rows: current.current.rows.map((r) =>
                          r.id === row.id ? { ...r, title: e.target.value } : r,
                        ),
                      })
                    }
                  />
                </label>
                <div className="batch-row-status">
                  <span
                    className={`import-status ${preparationFailed || row.state === "failed" ? "is-error" : row.state === "uploaded" ? "is-imported" : "is-new"}`}
                    role="status"
                  >
                    {row.state === "uploading" && (
                      <LoaderCircle size={13} className="spinning" />
                    )}
                    {status}
                  </span>
                  {row.state === "failed" && (
                    <Button
                      variant="ghost"
                      disabled={!canUpload}
                      onClick={() => void upload(row.id)}
                    >
                      <RotateCw size={13} />
                      重试上传
                    </Button>
                  )}
                  {preparationFailed && server?.prepare_job_id && (
                    <Button
                      variant="ghost"
                      disabled={busy}
                      onClick={async () => {
                        try {
                          await api(`/jobs/${server.prepare_job_id}/retry`, {
                            method: "POST",
                          });
                          await manifest.refetch();
                        } catch (e) {
                          setError((e as Error).message);
                        }
                      }}
                    >
                      重试准备
                    </Button>
                  )}
                  {!row.episodeId && !frozen && (
                    <button
                      className="icon-button"
                      aria-label={`移除 ${row.name}`}
                      onClick={() =>
                        commit({
                          ...current.current,
                          rows: current.current.rows
                            .filter((r) => r.id !== row.id)
                            .map((r, i) => ({ ...r, episodeNo: i + 1 })),
                        })
                      }
                    >
                      <X size={15} />
                    </button>
                  )}
                </div>
                {(problems[index] ||
                  row.error ||
                  (preparationFailed && server?.prepare_error?.message)) && (
                  <p className="batch-row-error">
                    {problems[index] ||
                      row.error ||
                      server?.prepare_error?.message}
                  </p>
                )}
                {row.state === "uploading" && (
                  <div
                    className="batch-row-progress"
                    role="progressbar"
                    aria-label={`${row.name} 上传进度`}
                    aria-valuenow={progress}
                    aria-valuemin={0}
                    aria-valuemax={100}
                  >
                    <i style={{ width: `${progress}%` }} />
                  </div>
                )}
              </article>
            );
          })}
        </section>
      )}
      {(error || quota || storageError) && (
        <p className="batch-warning" role="alert">
          {error || quota || storageError}
        </p>
      )}
      {notice && (
        <p className="batch-notice" role="status">
          {notice}
        </p>
      )}
      {rows.length > 0 && (
        <footer className="product-card batch-footer workspace-footer">
          <div className="workspace-footer-copy">
            {!allUploaded ? (
              <>
                <strong>上传视频，整理剧集</strong>
                <p>上传后可调整顺序和标题，再确认生成。</p>
              </>
            ) : (
              <>
                <strong>上传完成，请确认剧集顺序与标题</strong>
                <p>
                  确认后进入批量生成页。已有剧本保留，只为缺失剧本调用真实模型。
                </p>
              </>
            )}
            <label className="generation-quality">
              生成方式
              <select
                aria-label="剧本生成方式"
                value={draft.quality}
                disabled={frozen}
                onChange={(e) =>
                  commit({
                    ...current.current,
                    quality: e.target.value as Workspace["quality"],
                  })
                }
              >
                <option value="balanced">标准 · 兼顾人物与速度</option>
                <option value="accurate">精细 · 更充分理解</option>
                <option value="fast">快速 · 优先出稿</option>
              </select>
            </label>
          </div>
          <div className="batch-footer-actions">
            <span aria-live="polite">
              已上传 {imported} / {rows.length}
            </span>
            {busy && controller.current ? (
              <Button
                variant="outline"
                onClick={() => controller.current?.abort()}
              >
                <Pause size={15} />
                暂停上传
              </Button>
            ) : !allUploaded ? (
              <Button disabled={!canUpload} onClick={() => void upload()}>
                <Upload size={15} />
                {rows.some((r) => r.state === "paused" || r.state === "failed")
                  ? "继续上传未完成项"
                  : `上传 ${rows.filter((r) => r.state !== "uploaded").length} 个视频`}
              </Button>
            ) : (
              <Button
                disabled={
                  busy ||
                  generationLocked ||
                  !ready ||
                  !!storageError ||
                  (conflict && !draft.confirmation) ||
                  !!quota
                }
                onClick={() => void save(true)}
              >
                {busy ? (
                  <LoaderCircle size={15} className="spinning" />
                ) : (
                  <ArrowRight size={15} />
                )}
                确认顺序并
                {manifest.data?.episodes.every((e) => e.current_script_id)
                  ? "查看剧本"
                  : "生成剧本"}
              </Button>
            )}
            {!hasNew && dirty && (
              <Button
                variant="outline"
                disabled={
                  busy ||
                  generationLocked ||
                  (conflict && !draft.save) ||
                  !!storageError
                }
                onClick={() => void save(false)}
              >
                保存顺序与标题
              </Button>
            )}
          </div>
        </footer>
      )}
      <aside className="batch-footnote">
        <FileVideo size={15} />
        <p>
          {options.data ? `当前最多 ${options.data.max_episodes} 集。` : ""}
          上传和排序不会启动
          AI。确认生成后按实际模型用量计费；刷新后需重新关联未完成的原文件，已完成分片可继续使用。
        </p>
      </aside>
    </main>
  );
}
