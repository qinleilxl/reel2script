import { useState, type ReactNode } from "react";

import { Link } from "react-router-dom";

import { useQueryClient } from "@tanstack/react-query";

import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  FileText,
  Film,
  FolderClosed,
  LoaderCircle,
  Trash2,
} from "lucide-react";

import { api } from "../../lib/api/client";

import { Button } from "../../components/ui/button";

import { Dialog } from "../../components/ui/dialog";

import { ProjectGlyph } from "../Library";

import { durationLabel, type Project } from "../../lib/library";

import { terminal } from "../../lib/types";

import {
  dateLabel,
  editorUrl,
  type Activity,
  type EpisodeSummary,
  type Role,
} from "../../lib/product";

export function Cover({
  project,
  large = false,
}: {
  project: Pick<Project, "name" | "cover_asset_id">;
  large?: boolean;
}) {
  return (
    <div className={`product-cover ${large ? "large" : ""}`}>
      {project.cover_asset_id ? (
        <img
          src={`/api/v1/images/${project.cover_asset_id}`}
          alt={`${project.name}封面`}
        />
      ) : (
        <ProjectGlyph name={project.name} />
      )}
    </div>
  );
}

export function State({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: string;
}) {
  return (
    <span className={`status-badge tone-${tone}`}>
      <i />
      {children}
    </span>
  );
}

export function Loading() {
  return (
    <div className="product-loading" role="status">
      <LoaderCircle className="spinning" size={20} />
      正在加载…
    </div>
  );
}

export function Empty({
  title,
  text,
  children,
}: {
  title: string;
  text?: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <FolderClosed size={32} />
      <h2>{title}</h2>
      {text && <p>{text}</p>}
      {children}
    </div>
  );
}

export function Stats({
  items,
}: {
  items: { label: string; value: number; icon: typeof Film; unit?: string }[];
}) {
  return (
    <div className="product-stats">
      {items.map(({ label, value, icon: Icon, unit }) => (
        <div className="product-stat" key={label}>
          <span className="stat-icon">
            <Icon size={23} />
          </span>
          <div>
            <span>{label}</span>
            <strong>
              {value.toLocaleString()}
              <small>{unit ?? "个"}</small>
            </strong>
          </div>
        </div>
      ))}
    </div>
  );
}

export function Pagination({
  total,
  page,
  size,
  onPage,
}: {
  total: number;
  page: number;
  size: number;
  onPage: (n: number) => void;
}) {
  const max = Math.max(1, Math.ceil(total / size));
  return (
    <div className="product-pagination">
      <span>共 {total} 项</span>
      <div>
        <Button
          variant="outline"
          aria-label="上一页"
          disabled={page <= 1}
          onClick={() => onPage(page - 1)}
        >
          <ChevronLeft size={15} />
        </Button>
        <span>
          {page} / {max}
        </span>
        <Button
          variant="outline"
          aria-label="下一页"
          disabled={page >= max}
          onClick={() => onPage(page + 1)}
        >
          <ChevronRight size={15} />
        </Button>
      </div>
    </div>
  );
}

export function EpisodeTable({
  projectId,
  rows,
  selected,
  onSelect,
  onTitle,
}: {
  projectId: string;
  rows: EpisodeSummary[];
  selected?: Set<string>;
  onSelect?: (id: string) => void;
  onTitle?: (e: EpisodeSummary, title: string) => void;
}) {
  return (
    <div className="table-scroll">
      <table className="episode-table">
        <thead>
          <tr>
            {selected && <th>选择</th>}
            <th>集数 / 标题</th>
            <th>来源</th>
            <th>时长</th>
            <th>生成状态</th>
            <th>对白</th>
            <th>校对</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((e) => (
            <tr key={e.id}>
              {selected && (
                <td>
                  <input
                    type="checkbox"
                    aria-label={`选择第${e.episode_no}集`}
                    checked={selected.has(e.id)}
                    onChange={() => onSelect?.(e.id)}
                  />
                </td>
              )}
              <td>
                <strong>第 {e.episode_no} 集</strong>
                {onTitle ? (
                  <input
                    className="episode-title-input"
                    aria-label={`第${e.episode_no}集标题`}
                    key={`${e.id}:${e.title}`}
                    defaultValue={e.title}
                    placeholder="添加标题"
                    maxLength={200}
                    onBlur={(event) => {
                      if (event.target.value.trim() !== e.title)
                        onTitle(e, event.target.value.trim());
                    }}
                  />
                ) : (
                  <p className="muted">{e.title || "未设置标题"}</p>
                )}
              </td>
              <td>
                {e.source === "link"
                  ? "视频链接"
                  : e.source === "upload"
                    ? "本地视频"
                    : "—"}
              </td>
              <td>{durationLabel(e.duration_ms)}</td>
              <td>
                <State tone={e.status_tone}>{e.status_label}</State>
                {e.latest_generation?.error && (
                  <p
                    className="row-error"
                    title={e.latest_generation.error.message}
                  >
                    {e.latest_generation.error.message}
                  </p>
                )}
              </td>
              <td>{e.dialogue_count ?? "—"}</td>
              <td>
                {e.review_completed_at ? (
                  <State tone="ready">已完成</State>
                ) : e.current_script_id ? (
                  "未完成"
                ) : (
                  "—"
                )}
              </td>
              <td>
                <Button
                  variant={e.current_script_id ? "outline" : "ghost"}
                  asChild
                >
                  <Link to={editorUrl(projectId, e.id)}>
                    {e.current_script_id ? "校对剧本" : "查看进度"}
                    <ArrowRight size={13} />
                  </Link>
                </Button>
                {selected && (
                  <DeleteEpisodeControl projectId={projectId} episode={e} />
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function RoleAvatar({
  role,
}: {
  role: Pick<Role, "name" | "avatar_asset_id">;
}) {
  return (
    <span className="role-avatar">
      {role.avatar_asset_id ? (
        <img
          src={`/api/v1/images/${role.avatar_asset_id}`}
          alt={`${role.name}参考头像`}
        />
      ) : (
        role.name.slice(0, 1)
      )}
    </span>
  );
}

export function ActivityRows({
  rows,
  projectId,
}: {
  rows: Activity[];
  projectId: string;
}) {
  const labels: Record<string, string> = {
    prepare: "准备视频",
    import: "导入视频",
    analyze: "生成剧本",
    range: "重新生成区间",
    export: "导出文件",
    edit: "修改当前稿",
    cleanup: "清理数据",
    thumbnails: "准备视频预览",
    role: "更新角色资料",
  };
  return (
    <div className="product-activity">
      {rows.map((row) => (
        <Link
          key={row.id}
          to={
            row.type === "role" || !row.episode_id
              ? `/projects/${projectId}/characters`
              : `${editorUrl(projectId, row.episode_id)}${row.type === "edit" ? "" : `?job=${row.id}`}`
          }
        >
          <span className="stat-icon">
            <FileText size={18} />
          </span>
          <div>
            <strong>
              {row.type === "role" ? row.title : `第 ${row.episode_no} 集`} ·{" "}
              {labels[row.type] ?? "处理任务"}
            </strong>
            <p>
              {row.error?.message ??
                (row.type === "role"
                  ? "项目角色库"
                  : terminal(row.state)
                    ? "已结束"
                    : "正在处理")}
            </p>
          </div>
          <time>{dateLabel(row.at)}</time>
          <ChevronRight size={15} />
        </Link>
      ))}
    </div>
  );
}

export function DeleteEpisodeControl({
  projectId,
  episode,
}: {
  projectId: string;
  episode: EpisodeSummary;
}) {
  const [open, setOpen] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const client = useQueryClient();
  return (
    <>
      <Button
        variant="ghost"
        aria-label={`删除第${episode.episode_no}集`}
        onClick={() => setOpen(true)}
      >
        <Trash2 size={13} />
      </Button>
      {open && (
        <Dialog
          title={`删除第 ${episode.episode_no} 集？`}
          description="将停止该集任务，清理该集素材、当前稿和相关导出；其他剧集与共享角色保留。删除后无法在产品中恢复。"
          onClose={() => setOpen(false)}
          busy={busy}
        >
          {error && <p className="error">{error}</p>}
          <div className="dialog-actions">
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => setOpen(false)}
            >
              取消
            </Button>
            <Button
              className="button-danger"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  await api(`/episodes/${episode.id}`, { method: "DELETE" });
                  await Promise.all([
                    client.invalidateQueries({
                      queryKey: ["episode-summaries", projectId],
                    }),
                    client.invalidateQueries({
                      queryKey: ["overview", projectId],
                    }),
                    client.invalidateQueries({
                      queryKey: ["script-book", projectId],
                    }),
                    client.invalidateQueries({
                      queryKey: ["project-summaries"],
                    }),
                  ]);
                  setOpen(false);
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              确认删除
            </Button>
          </div>
        </Dialog>
      )}
    </>
  );
}
