import type { KeyboardEventHandler, PointerEventHandler } from "react";
import {
  ArrowUp,
  ArrowDown,
  Check,
  FileVideo,
  GripVertical,
  LoaderCircle,
  RotateCw,
  X,
} from "lucide-react";
import { Button } from "../ui/button";
import { bytesLabel } from "../../lib/upload";
import type { ImportRow, ImportManifest } from "../../lib/import-workspace";

type Props = {
  row: ImportRow;
  index: number;
  total: number;
  server?: ImportManifest["episodes"][number];
  dragging: boolean;
  frozen: boolean;
  generationLocked: boolean;
  canUpload: boolean;
  busy: boolean;
  problem: string;
  onDragStart: PointerEventHandler<HTMLButtonElement>;
  onDragMove: PointerEventHandler<HTMLButtonElement>;
  onDragEnd: PointerEventHandler<HTMLButtonElement>;
  onDragKey: KeyboardEventHandler<HTMLButtonElement>;
  onMove: (direction: -1 | 1) => void;
  onTitle: (title: string) => void;
  onRetryUpload: () => void;
  onRetryPrepare: () => void;
  onRemove: () => void;
};
export function ImportRowItem({
  row,
  index,
  total,
  server,
  dragging,
  frozen,
  generationLocked,
  canUpload,
  busy,
  problem,
  onDragStart,
  onDragMove,
  onDragEnd,
  onDragKey,
  onMove,
  onTitle,
  onRetryUpload,
  onRetryPrepare,
  onRemove,
}: Props) {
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
      className={`batch-row state-${row.state} origin-${row.origin} ${dragging ? "is-sorting" : ""}`}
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
            onPointerDown={onDragStart}
            onPointerMove={onDragMove}
            onPointerUp={onDragEnd}
            onPointerCancel={onDragEnd}
            onKeyDown={onDragKey}
          >
            <GripVertical size={17} />
          </button>
          <button
            aria-label={`第 ${index + 1} 集上移`}
            disabled={frozen || generationLocked || index === 0}
            onClick={() => onMove(-1)}
          >
            <ArrowUp size={11} />
          </button>
          <button
            aria-label={`第 ${index + 1} 集下移`}
            disabled={frozen || generationLocked || index === total - 1}
            onClick={() => onMove(1)}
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
          onChange={(e) => onTitle(e.target.value)}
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
          <Button variant="ghost" disabled={!canUpload} onClick={onRetryUpload}>
            <RotateCw size={13} />
            重试上传
          </Button>
        )}
        {preparationFailed && server?.prepare_job_id && (
          <Button variant="ghost" disabled={busy} onClick={onRetryPrepare}>
            重试准备
          </Button>
        )}
        {!row.episodeId && !frozen && (
          <button
            className="icon-button"
            aria-label={`移除 ${row.name}`}
            onClick={onRemove}
          >
            <X size={15} />
          </button>
        )}
      </div>
      {(problem ||
        row.error ||
        (preparationFailed && server?.prepare_error?.message)) && (
        <p className="batch-row-error">
          {problem || row.error || server?.prepare_error?.message}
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
}
