import { useState } from "react";

import { Link } from "react-router-dom";

import { useQuery } from "@tanstack/react-query";

import {
  ArrowRight,
  CheckCircle2,
  Clock3,
  Download,
  FileText,
  FolderClosed,
  Plus,
  Search,
  Settings2,
} from "lucide-react";

import { api } from "../../lib/api/client";

import { Button } from "../../components/ui/button";

import { ErrorBanner } from "../Library";

import {
  dateLabel,
  projectStatus,
  type Paged,
  type ProjectSummary,
} from "../../lib/product";
import { Cover, Empty, Loading, Pagination, State, Stats } from "./shared";

export function MyProjects() {
  const [search, setSearch] = useState(""),
    [status, setStatus] = useState(""),
    [genre, setGenre] = useState(""),
    [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["project-summaries", page, search, status, genre],
    queryFn: () =>
      api<
        Paged<ProjectSummary> & {
          stats: {
            total: number;
            processing: number;
            review: number;
            completed: number;
          };
          genres: string[];
        }
      >(
        `/project-summaries?${new URLSearchParams({ page: String(page), search, status, genre })}`,
      ),
    refetchInterval: (q) => (q.state.data?.stats.processing ? 15000 : false),
  });
  const data = query.data;
  return (
    <main className="product-page">
      <div className="product-heading">
        <div>
          <h1>我的短剧</h1>
          <p>管理作品、整理剧集，从成片回到剧本。</p>
        </div>
      </div>
      <ErrorBanner error={query.error} retry={() => void query.refetch()} />
      {query.isPending ? (
        <Loading />
      ) : (
        <>
          {!!data?.stats.total && (
            <Stats
              items={[
                {
                  label: "项目总数",
                  value: data.stats.total,
                  icon: FolderClosed,
                },
                { label: "处理中", value: data.stats.processing, icon: Clock3 },
                { label: "待校对", value: data.stats.review, icon: FileText },
                {
                  label: "已完成",
                  value: data.stats.completed,
                  icon: CheckCircle2,
                },
              ]}
            />
          )}
          <div className="product-toolbar">
            <Button asChild>
              <Link to="/projects/new">
                <Plus size={17} />
                新建项目
              </Link>
            </Button>
            <div className="product-filters">
              <label className="search-input">
                <Search size={16} />
                <input
                  aria-label="搜索项目名称"
                  placeholder="搜索项目名称"
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setPage(1);
                  }}
                />
              </label>
              <select
                aria-label="项目状态"
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">全部状态</option>
                {Object.entries(projectStatus).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
              {!!data?.genres.length && (
                <select
                  aria-label="项目题材"
                  value={genre}
                  onChange={(e) => {
                    setGenre(e.target.value);
                    setPage(1);
                  }}
                >
                  <option value="">全部题材</option>
                  {data.genres.map((g) => (
                    <option key={g}>{g}</option>
                  ))}
                </select>
              )}
              <span className="muted sort-label">最近更新 ↓</span>
            </div>
          </div>
          {!data?.items.length ? (
            <Empty
              title={
                data?.stats.total ? "没有匹配的项目" : "创建你的第一部短剧"
              }
              text={
                data?.stats.total
                  ? "试试其他名称或筛选条件。"
                  : "添加视频，整理顺序，再生成和校对剧本。"
              }
            />
          ) : (
            <section className="product-card project-table">
              <table>
                <thead>
                  <tr>
                    <th>项目信息</th>
                    <th>题材</th>
                    <th>实际集数</th>
                    <th>生成进度</th>
                    <th>角色数</th>
                    <th>最近更新</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <div className="project-table-identity">
                          <Cover project={p} />
                          <div>
                            <Link
                              className="project-name"
                              to={`/projects/${p.id}`}
                            >
                              {p.name}
                            </Link>
                            {p.description && <p>{p.description}</p>}
                            <State
                              tone={
                                p.status === "completed"
                                  ? "ready"
                                  : p.status === "processing"
                                    ? "working"
                                    : "neutral"
                              }
                            >
                              {projectStatus[p.status]}
                            </State>
                            {p.failed_count > 0 && (
                              <small className="warning-text">
                                {p.failed_count} 集最近生成失败
                              </small>
                            )}
                          </div>
                        </div>
                      </td>
                      <td data-label="题材">{p.genre || "—"}</td>
                      <td data-label="实际集数">{p.episode_count} 集</td>
                      <td data-label="生成进度">
                        <span>
                          {p.generated_count} / {p.episode_count || "—"}
                        </span>
                        <div className="small-progress">
                          <i
                            style={{
                              width: `${p.episode_count ? (p.generated_count / p.episode_count) * 100 : 0}%`,
                            }}
                          />
                        </div>
                      </td>
                      <td data-label="角色数">{p.character_count}</td>
                      <td data-label="最近更新">
                        <time>{dateLabel(p.updated_at)}</time>
                      </td>
                      <td>
                        <div className="project-actions">
                          <Button asChild>
                            <Link to={`/projects/${p.id}`}>
                              进入项目
                              <ArrowRight size={15} />
                            </Link>
                          </Button>
                          <div>
                            <Button variant="outline" asChild>
                              <Link to={`/projects/${p.id}/export`}>
                                <Download size={14} />
                                导出
                              </Link>
                            </Button>
                            <Button
                              variant="ghost"
                              asChild
                              aria-label={`设置 ${p.name}`}
                            >
                              <Link to={`/projects/${p.id}/settings`}>
                                <Settings2 size={16} />
                              </Link>
                            </Button>
                          </div>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <Pagination
                total={data.total}
                page={page}
                size={20}
                onPage={setPage}
              />
            </section>
          )}
        </>
      )}
    </main>
  );
}
