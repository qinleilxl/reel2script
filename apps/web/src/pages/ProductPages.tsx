import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import {
  Link,
  NavLink,
  Outlet,
  useOutletContext,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clapperboard,
  Clock3,
  Download,
  FileText,
  Film,
  FolderClosed,
  LoaderCircle,
  Pencil,
  Plus,
  Search,
  Settings2,
  Trash2,
  Upload,
  Users,
  X,
} from "lucide-react";
import { api } from "../lib/api/client";
import { Button } from "../components/ui/button";
import { Dialog } from "../components/ui/dialog";
import { ImagePicker } from "../components/ImagePicker";
import { ErrorBanner, ProjectGlyph } from "./Library";
import { durationLabel, type Project } from "../lib/library";
import { terminal } from "../lib/types";
import {
  useOverview,
  useRoles,
  editorUrl,
  dateLabel,
  projectStatus,
  roleTypes,
  readPreferences,
  type Preferences,
  type Overview,
  type Paged,
  type ProjectSummary,
  type EpisodeSummary,
  type Role,
  type Activity,
  type ExportPreview,
} from "../lib/product";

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
function Empty({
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
function Stats({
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
    refetchInterval: 15000,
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
export function ProjectLayout() {
  const { projectId = "" } = useParams();
  const query = useOverview(projectId);
  if (query.isPending)
    return (
      <main className="product-page">
        <Loading />
      </main>
    );
  if (!query.data)
    return (
      <main className="product-page">
        <ErrorBanner error={query.error} retry={() => void query.refetch()} />
      </main>
    );
  const p = query.data.project;
  return (
    <main className="product-page project-page">
      <div className="product-breadcrumb">
        <Link to="/projects">我的短剧</Link>
        <span>/</span>
        <span>{p.name}</span>
      </div>
      <div className="product-heading">
        <div>
          <h1>{p.name}</h1>
          <p>
            {p.episode_count
              ? `已创建 ${p.episode_count} 集，已生成 ${p.generated_count} 集剧本`
              : "添加第一集视频，开始整理这部作品。"}
          </p>
        </div>
        <div className="heading-actions">
          <Button variant="outline" asChild>
            <Link to={`/projects/${projectId}/scripts`}>
              <BookOpen size={15} />
              整部阅读
            </Link>
          </Button>
          <Button asChild>
            <Link
              to={
                query.data.resume_episode_id
                  ? editorUrl(projectId, query.data.resume_episode_id)
                  : `/projects/${projectId}/import`
              }
            >
              {query.data.resume_episode_id ? (
                <Pencil size={16} />
              ) : (
                <Plus size={16} />
              )}
              {query.data.resume_episode_id
                ? "继续校对"
                : p.episode_count
                  ? "继续导入"
                  : "添加剧集"}
            </Link>
          </Button>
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
          <NavLink key={path} to={`/projects/${projectId}${path}`} end={!path}>
            {label}
          </NavLink>
        ))}
      </nav>
      <Outlet context={query.data} />
    </main>
  );
}
export function ProjectOverview() {
  const {
    project: p,
    episodes,
    characters,
    activity,
  } = useOutletContext<Overview>();
  return (
    <>
      <section className="product-card project-profile">
        <Cover project={p} large />
        <div>
          <div className="project-profile-title">
            <h2>{p.name}</h2>
            <span className="subtle-tag">短剧项目</span>
          </div>
          {p.description && <p>{p.description}</p>}
          <dl className="project-facts">
            <div>
              <dt>实际集数</dt>
              <dd>{p.episode_count} 集</dd>
            </div>
            <div>
              <dt>预计集数</dt>
              <dd>
                {p.expected_episodes ? `${p.expected_episodes} 集` : "未设置"}
              </dd>
            </div>
            <div>
              <dt>题材</dt>
              <dd>{p.genre || "未设置"}</dd>
            </div>
            <div>
              <dt>创建时间</dt>
              <dd>{dateLabel(p.created_at)}</dd>
            </div>
            <div>
              <dt>最近更新</dt>
              <dd>{dateLabel(p.updated_at)}</dd>
            </div>
          </dl>
        </div>
      </section>
      <Stats
        items={[
          {
            label: "已创建集数",
            value: p.episode_count,
            icon: Film,
            unit: "集",
          },
          {
            label: "已生成剧本",
            value: p.generated_count,
            icon: FileText,
            unit: "集",
          },
          {
            label: "校对完成",
            value: p.reviewed_count,
            icon: CheckCircle2,
            unit: "集",
          },
          { label: "角色数", value: p.character_count, icon: Users },
          {
            label: "对白总数",
            value: p.dialogue_count,
            icon: Clapperboard,
            unit: "句",
          },
        ]}
      />
      <div className="overview-columns">
        <section className="product-card">
          <div className="card-heading">
            <h2>剧集进度</h2>
            <Link to={`/projects/${p.id}/episodes`}>
              查看全部
              <ArrowRight size={14} />
            </Link>
          </div>
          {episodes.length ? (
            <EpisodeTable projectId={p.id} rows={episodes} />
          ) : (
            <Empty title="还没有剧集">
              <Button asChild>
                <Link to={`/projects/${p.id}/import`}>添加第一集</Link>
              </Button>
            </Empty>
          )}
        </section>
        <section className="product-card">
          <div className="card-heading">
            <h2>项目角色</h2>
            <Link to={`/projects/${p.id}/characters`}>
              管理角色库
              <ArrowRight size={14} />
            </Link>
          </div>
          <p className="muted">本项目剧集共用角色名称与身份。</p>
          <div className="overview-roles">
            {characters.map((c) => (
              <Link key={c.id} to={`/projects/${p.id}/characters?role=${c.id}`}>
                <RoleAvatar role={c} />
                <strong>{c.name}</strong>
                <small>
                  {c.episode_count} 集 · {c.dialogue_count} 句对白
                </small>
              </Link>
            ))}
            <Link
              className="new-role-tile"
              to={`/projects/${p.id}/characters?new=1`}
            >
              <span>
                <Plus size={25} />
              </span>
              <strong>新增角色</strong>
            </Link>
          </div>
          {!characters.length && (
            <p className="muted">
              可先添加角色，也可在生成后整理识别到的人物。
            </p>
          )}
        </section>
      </div>
      {!!activity.length && (
        <section className="product-card">
          <div className="card-heading">
            <h2>最近操作</h2>
            <Link to={`/projects/${p.id}/activity`}>
              查看任务记录
              <ArrowRight size={14} />
            </Link>
          </div>
          <ActivityRows rows={activity} projectId={p.id} />
        </section>
      )}
    </>
  );
}
function EpisodeTable({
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
export function ProjectEpisodes() {
  const { project: p } = useOutletContext<Overview>();
  const client = useQueryClient(),
    navigate = useNavigate();
  const [page, setPage] = useState(1),
    [search, setSearch] = useState(""),
    [status, setStatus] = useState(""),
    [selected, setSelected] = useState(new Set<string>()),
    [error, setError] = useState(""),
    [confirm, setConfirm] = useState<null | boolean>(null),
    [busy, setBusy] = useState(false);
  const query = useQuery({
    queryKey: ["episode-summaries", p.id, page, search, status],
    queryFn: () =>
      api<Paged<EpisodeSummary>>(
        `/projects/${p.id}/episode-summaries?${new URLSearchParams({ page: String(page), search, status })}`,
      ),
    refetchInterval: 5000,
  });
  async function generate(replace: boolean) {
    setBusy(true);
    setError("");
    try {
      await api(`/projects/${p.id}/generation-batches`, {
        method: "POST",
        body: {
          episode_ids: [...selected],
          quality: p.default_quality,
          replace_existing: replace,
        },
      });
      setConfirm(null);
      navigate(`/projects/${p.id}/scripts`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="product-toolbar">
        <div className="heading-actions">
          <Button asChild>
            <Link to={`/projects/${p.id}/episodes/new`}>
              <Plus size={16} />
              新增剧集
            </Link>
          </Button>
          <Button variant="outline" asChild>
            <Link to={`/projects/${p.id}/import`}>
              <Upload size={15} />
              {p.episode_count ? "继续导入 / 排序" : "批量导入"}
            </Link>
          </Button>
        </div>
        <div className="product-filters">
          <label className="search-input">
            <Search size={16} />
            <input
              aria-label="搜索剧集标题"
              value={search}
              placeholder="搜索剧集标题"
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
            />
          </label>
          <select
            aria-label="剧集筛选"
            value={status}
            onChange={(e) => {
              setStatus(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部剧集</option>
            <option value="missing">未生成</option>
            <option value="review">待校对</option>
            <option value="completed">校对完成</option>
          </select>
        </div>
      </div>
      {selected.size > 0 && (
        <div className="selection-bar">
          <strong>已选 {selected.size} 集</strong>
          <Button variant="outline" onClick={() => setConfirm(false)}>
            生成缺失
          </Button>
          <Button variant="outline" onClick={() => setConfirm(true)}>
            重新生成所选
          </Button>
          <Button variant="outline" asChild>
            <Link
              to={`/projects/${p.id}/export?episodes=${[...selected].join(",")}`}
            >
              导出所选
            </Link>
          </Button>
          <button onClick={() => setSelected(new Set())}>取消选择</button>
        </div>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <ErrorBanner error={query.error} retry={() => void query.refetch()} />
      <section className="product-card">
        {query.isPending ? (
          <Loading />
        ) : query.data?.items.length ? (
          <>
            <EpisodeTable
              projectId={p.id}
              rows={query.data.items}
              selected={selected}
              onSelect={(id) =>
                setSelected((previous) => {
                  const next = new Set(previous);
                  next.has(id) ? next.delete(id) : next.add(id);
                  return next;
                })
              }
              onTitle={async (e, title) => {
                try {
                  await api(`/episodes/${e.id}`, {
                    method: "PATCH",
                    body: { title, expected_title: e.title },
                  });
                  await client.invalidateQueries({
                    queryKey: ["episode-summaries", p.id],
                  });
                  await client.invalidateQueries({
                    queryKey: ["overview", p.id],
                  });
                } catch (reason) {
                  setError((reason as Error).message);
                }
              }}
            />
            <Pagination
              total={query.data.total}
              page={page}
              size={20}
              onPage={setPage}
            />
          </>
        ) : (
          <Empty title="没有匹配的剧集" text="添加视频，或调整当前筛选。" />
        )}
      </section>
      {confirm !== null && (
        <Dialog
          title={confirm ? "重新生成所选剧集" : "生成缺失剧本"}
          description={
            confirm
              ? `将替换所选 ${selected.size} 集的当前剧本，包含手工修改。`
              : "只生成所选范围中尚无当前稿的剧集，已有稿跳过。"
          }
          onClose={() => setConfirm(null)}
          busy={busy}
        >
          {error && <p className="error">{error}</p>}
          <div className="dialog-actions">
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => setConfirm(null)}
            >
              取消
            </Button>
            <Button disabled={busy} onClick={() => void generate(confirm)}>
              {busy ? "提交中…" : "确认生成"}
            </Button>
          </div>
        </Dialog>
      )}
    </>
  );
}
export function ProjectForm({ project }: { project?: Project }) {
  const client = useQueryClient(),
    navigate = useNavigate();
  const [busy, setBusy] = useState(false),
    [imageBusy, setImageBusy] = useState(false),
    [imageId, setImageId] = useState(project?.cover_asset_id ?? null),
    [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const action = (event.nativeEvent as SubmitEvent).submitter?.getAttribute(
      "value",
    );
    const values = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      const result = await api<Project>(
        project ? `/projects/${project.id}` : "/projects",
        {
          method: project ? "PATCH" : "POST",
          body: {
            name: String(values.get("name")).trim(),
            description: String(values.get("description")).trim(),
            genre: String(values.get("genre")).trim(),
            expected_episodes: values.get("expected")
              ? Number(values.get("expected"))
              : null,
            source_language: values.get("language") || "zh",
            default_quality: values.get("quality") || "balanced",
            cover_asset_id: imageId,
          },
        },
      );
      await Promise.all([
        client.invalidateQueries({ queryKey: ["projects"] }),
        client.invalidateQueries({ queryKey: ["project-summaries"] }),
        client.invalidateQueries({ queryKey: ["overview", result.id] }),
        client.invalidateQueries({ queryKey: ["project", result.id] }),
      ]);
      navigate(`/projects/${result.id}${action === "import" ? "/import" : ""}`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="product-card project-form" onSubmit={submit}>
      <div className="card-heading">
        <h2>{project ? "基本信息" : "项目资料"}</h2>
        <span className="muted">仅项目名称必填</span>
      </div>
      <ImagePicker
        label="项目封面"
        value={imageId}
        onChange={setImageId}
        onBusy={setImageBusy}
        projectId={project?.id}
      />
      <label>
        项目名称
        <input
          autoFocus
          name="name"
          required
          maxLength={200}
          defaultValue={project?.name}
          placeholder="输入短剧名称"
          disabled={busy}
        />
      </label>
      <label>
        项目简介
        <textarea
          name="description"
          rows={4}
          maxLength={5000}
          defaultValue={project?.description}
          placeholder="简要介绍这部作品（选填）"
          disabled={busy}
        />
      </label>
      <div className="form-grid">
        <label>
          题材
          <input
            name="genre"
            maxLength={100}
            defaultValue={project?.genre}
            placeholder="例如：古装、都市（选填）"
            disabled={busy}
          />
        </label>
        <label>
          预计集数
          <input
            name="expected"
            type="number"
            min={1}
            max={10000}
            defaultValue={project?.expected_episodes ?? ""}
            placeholder="选填，不作为上传上限"
            disabled={busy}
          />
        </label>
        <label>
          素材语言
          <select
            name="language"
            defaultValue={project?.source_language ?? "zh"}
            disabled={busy}
          >
            <option value="zh">中文</option>
            <option value="auto">自动识别</option>
            <option value="en">英语</option>
          </select>
        </label>
        <label>
          默认生成方式
          <select
            name="quality"
            defaultValue={project?.default_quality ?? "balanced"}
            disabled={busy}
          >
            <option value="balanced">标准</option>
            <option value="fast">快速</option>
            <option value="accurate">精细</option>
          </select>
          <small>仅用于之后提交的新任务</small>
        </label>
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="form-actions">
        <Button
          disabled={busy || imageBusy}
          type="submit"
          value={project ? "save" : "import"}
        >
          {busy ? "保存中…" : project ? "保存项目信息" : "创建并添加剧集"}
          <ArrowRight size={15} />
        </Button>
        {!project && (
          <Button
            disabled={busy || imageBusy}
            variant="outline"
            type="submit"
            value="create"
          >
            仅创建项目
          </Button>
        )}
      </div>
    </form>
  );
}
export function NewProject() {
  return (
    <main className="product-page form-page">
      <Link className="back-link" to="/projects">
        <ArrowLeft size={15} />
        我的短剧
      </Link>
      <div className="product-heading">
        <div>
          <h1>新建项目</h1>
          <p>一部作品，一个项目。角色与剧集在这里集中管理。</p>
        </div>
      </div>
      <ProjectForm />
    </main>
  );
}
export function ProjectSettings() {
  const { project } = useOutletContext<Overview>();
  const [deleting, setDeleting] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const client = useQueryClient(),
    navigate = useNavigate();
  return (
    <>
      <ProjectForm key={project.id} project={project} />
      <section className="product-card danger-zone">
        <div>
          <h2>删除项目</h2>
          <p>将停止相关任务，清理本项目视频、剧本、角色和导出文件。</p>
        </div>
        <Button variant="outline" onClick={() => setDeleting(true)}>
          <Trash2 size={15} />
          删除项目
        </Button>
      </section>
      {deleting && (
        <Dialog
          title={`删除“${project.name}”？`}
          description={`包括 ${project.episode_count} 集视频、当前稿、项目角色及导出文件。此操作会清理私有存储，无法在产品中恢复。`}
          onClose={() => setDeleting(false)}
          busy={busy}
        >
          {error && <p className="error">{error}</p>}
          <div className="dialog-actions">
            <Button
              variant="outline"
              onClick={() => setDeleting(false)}
              disabled={busy}
            >
              取消
            </Button>
            <Button
              className="button-danger"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                try {
                  await api(`/projects/${project.id}`, { method: "DELETE" });
                  await client.invalidateQueries({ queryKey: ["projects"] });
                  await client.invalidateQueries({
                    queryKey: ["project-summaries"],
                  });
                  navigate("/projects");
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              确认删除项目
            </Button>
          </div>
        </Dialog>
      )}
    </>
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
function RoleForm({
  projectId,
  role,
  onClose,
}: {
  projectId: string;
  role?: Role;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [imageBusy, setImageBusy] = useState(false),
    [imageId, setImageId] = useState(role?.avatar_asset_id ?? null);
  return (
    <Dialog
      title={role ? "编辑角色" : "新增项目角色"}
      onClose={onClose}
      busy={busy}
    >
      <form
        className="dialog-form"
        onSubmit={async (event) => {
          event.preventDefault();
          const values = new FormData(event.currentTarget);
          setBusy(true);
          try {
            await api(
              `/projects/${projectId}/characters${role ? `/${role.id}` : ""}`,
              {
                method: role ? "PATCH" : "POST",
                body: {
                  name: String(values.get("name")).trim(),
                  aliases: String(values.get("aliases"))
                    .split(/[，,、\n]/)
                    .map((s) => s.trim())
                    .filter(Boolean),
                  description: String(values.get("description")),
                  role_type: values.get("role_type"),
                  status: values.get("status"),
                  avatar_asset_id: imageId,
                  ...(role ? { expected_revision: role.revision } : {}),
                },
              },
            );
            await Promise.all([
              client.invalidateQueries({ queryKey: ["characters", projectId] }),
              client.invalidateQueries({ queryKey: ["overview", projectId] }),
              client.invalidateQueries({ queryKey: ["script"] }),
              client.invalidateQueries({ queryKey: ["screenplay"] }),
              client.invalidateQueries({ queryKey: ["project-summaries"] }),
            ]);
            onClose();
          } catch (e) {
            setError((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <ImagePicker
          label="参考头像"
          value={imageId}
          onChange={setImageId}
          onBusy={setImageBusy}
          projectId={projectId}
        />
        <label>
          角色姓名
          <input
            name="name"
            required
            autoFocus
            maxLength={200}
            defaultValue={role?.name}
          />
        </label>
        <label>
          别名
          <input
            name="aliases"
            defaultValue={role?.aliases.join("，")}
            placeholder="多个别名用逗号分隔"
          />
        </label>
        <label>
          人物描述
          <textarea
            name="description"
            rows={3}
            maxLength={5000}
            defaultValue={role?.description}
            placeholder="只填写有依据的人物信息（选填）"
          />
        </label>
        <div className="form-grid">
          <label>
            角色类型
            <select
              name="role_type"
              defaultValue={role?.role_type ?? "unspecified"}
            >
              {Object.entries(roleTypes).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            确认状态
            <select name="status" defaultValue={role?.status ?? "confirmed"}>
              <option value="confirmed">已确认</option>
              <option value="candidate">候选</option>
            </select>
          </label>
        </div>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {role && role.episode_count === 0 && (
          <details className="role-delete">
            <summary>删除未引用角色</summary>
            <p>该角色尚未被当前稿引用，删除后将退出角色库。</p>
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              onClick={async () => {
                setBusy(true);
                setError("");
                try {
                  await api(`/projects/${projectId}/characters/${role.id}`, {
                    method: "DELETE",
                  });
                  await Promise.all([
                    client.invalidateQueries({
                      queryKey: ["characters", projectId],
                    }),
                    client.invalidateQueries({
                      queryKey: ["overview", projectId],
                    }),
                    client.invalidateQueries({
                      queryKey: ["project-summaries"],
                    }),
                  ]);
                  onClose();
                } catch (reason) {
                  setError((reason as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              确认删除角色
            </Button>
          </details>
        )}
        <div className="dialog-actions">
          <Button
            type="button"
            variant="outline"
            onClick={onClose}
            disabled={busy}
          >
            取消
          </Button>
          <Button type="submit" disabled={busy || imageBusy}>
            {busy ? "保存中…" : "保存角色"}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
export function ProjectCharacters() {
  const { project } = useOutletContext<Overview>();
  const query = useRoles(project.id),
    client = useQueryClient();
  const [params] = useSearchParams();
  const [selected, setSelected] = useState(params.get("role") ?? ""),
    [search, setSearch] = useState(""),
    [filter, setFilter] = useState(""),
    [form, setForm] = useState<Role | true | null>(
      params.has("new") ? true : null,
    ),
    [merging, setMerging] = useState(false),
    [target, setTarget] = useState(""),
    [sources, setSources] = useState(new Set<string>()),
    [impact, setImpact] = useState<{
      preview_token: string;
      dialogue_count: number;
      episodes: {
        episode_id: string;
        episode_no: number;
        dialogue_count: number;
      }[];
    } | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const roles = query.data?.items ?? [];
  const focused = roles.find((c) => c.id === selected) ?? roles[0];
  const rows = roles.filter(
    (c) =>
      (!filter || c.status === filter) &&
      [c.name, ...c.aliases].some((n) => n.includes(search)),
  );
  return (
    <>
      <div className="section-intro">
        <h2>项目角色库</h2>
        <p>统一管理人物身份与名称。改名会同步到各集当前稿及之后的导出。</p>
      </div>
      {query.data && (
        <Stats
          items={[
            { label: "角色总数", value: query.data.stats.total, icon: Users },
            {
              label: "已确认",
              value: query.data.stats.confirmed,
              icon: CheckCircle2,
            },
            {
              label: "候选角色",
              value: query.data.stats.candidate,
              icon: Users,
            },
            {
              label: "有对白引用",
              value: query.data.stats.referenced,
              icon: FileText,
            },
          ]}
        />
      )}
      <div className="product-toolbar">
        <div className="heading-actions">
          <Button onClick={() => setForm(true)}>
            <Plus size={16} />
            新增角色
          </Button>
          {roles.length >= 2 && (
            <Button
              variant="outline"
              onClick={() => {
                setTarget(focused?.id ?? roles[0].id);
                setSources(new Set());
                setImpact(null);
                setMerging(true);
              }}
            >
              合并角色
            </Button>
          )}
        </div>
        <div className="product-filters">
          <label className="search-input">
            <Search size={16} />
            <input
              aria-label="搜索角色姓名或别名"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜索姓名或别名"
            />
          </label>
          <select
            aria-label="角色状态"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          >
            <option value="">全部角色</option>
            <option value="confirmed">已确认</option>
            <option value="candidate">候选</option>
          </select>
        </div>
      </div>
      <ErrorBanner error={query.error} retry={() => void query.refetch()} />
      <div className="characters-columns">
        <section className="role-grid">
          {query.isPending ? (
            <Loading />
          ) : rows.length ? (
            rows.map((c) => (
              <article
                className={`product-card role-card ${focused?.id === c.id ? "selected" : ""}`}
                key={c.id}
              >
                <button
                  className="role-select"
                  onClick={() => setSelected(c.id)}
                >
                  <RoleAvatar role={c} />
                  <span>
                    <strong>{c.name}</strong>
                    <small>{roleTypes[c.role_type]}</small>
                  </span>
                  <State tone={c.status === "confirmed" ? "ready" : "neutral"}>
                    {c.status === "confirmed" ? "已确认" : "候选"}
                  </State>
                </button>
                {c.aliases.length > 0 && (
                  <p className="role-aliases">别名：{c.aliases.join("、")}</p>
                )}
                <p className="role-description">
                  {c.description || "尚未添加描述"}
                </p>
                <div className="role-counts">
                  <span>出现在 {c.episode_count} 集</span>
                  <span>{c.dialogue_count} 句对白</span>
                </div>
                <Button variant="outline" onClick={() => setForm(c)}>
                  编辑角色
                </Button>
              </article>
            ))
          ) : (
            <section className="product-card">
              <Empty
                title={search ? "没有匹配的角色" : "还没有角色"}
                text="可以先手动添加，也可以在剧本生成后整理。"
              />
            </section>
          )}
        </section>
        <aside className="product-card role-usage">
          <div className="card-heading">
            <h2>跨集使用情况</h2>
          </div>
          {focused ? (
            <>
              <div className="role-usage-identity">
                <RoleAvatar role={focused} />
                <div>
                  <strong>{focused.name}</strong>
                  <p>
                    {focused.dialogue_count} 句对白 · {focused.episode_count}{" "}
                    集记录
                  </p>
                </div>
              </div>
              <p className="muted">
                出场记录来自各集当前人物表；对白数只统计该角色发言。
              </p>
              {focused.episodes.map((e) => (
                <Link
                  key={e.episode_id}
                  to={`${editorUrl(project.id, e.episode_id)}?character=${focused.id}`}
                >
                  <div>
                    <strong>第 {e.episode_no} 集</strong>
                    <small>{e.title || "未设置标题"}</small>
                  </div>
                  <span>{e.dialogue_count} 句</span>
                  <ChevronRight size={14} />
                </Link>
              ))}
              {!focused.episodes.length && (
                <p className="muted">尚未被当前稿引用。</p>
              )}
            </>
          ) : (
            <p className="muted">选择角色后查看引用。</p>
          )}
        </aside>
      </div>
      {form && (
        <RoleForm
          projectId={project.id}
          role={form === true ? undefined : form}
          onClose={() => setForm(null)}
        />
      )}
      {merging && (
        <Dialog
          title="合并项目角色"
          description="来源角色的当前引用将统一指向保留角色；原始识读记录仍可核对。"
          onClose={() => setMerging(false)}
          busy={busy}
        >
          <div className="dialog-form">
            <label>
              保留角色
              <select
                value={target}
                onChange={(e) => {
                  setTarget(e.target.value);
                  setSources(new Set());
                  setImpact(null);
                }}
              >
                {roles.map((c) => (
                  <option value={c.id} key={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <fieldset>
              <legend>合并这些来源角色</legend>
              {roles
                .filter((c) => c.id !== target)
                .map((c) => (
                  <label className="check-row" key={c.id}>
                    <input
                      type="checkbox"
                      checked={sources.has(c.id)}
                      onChange={() => {
                        setSources((prev) => {
                          const n = new Set(prev);
                          n.has(c.id) ? n.delete(c.id) : n.add(c.id);
                          return n;
                        });
                        setImpact(null);
                      }}
                    />
                    {c.name}
                  </label>
                ))}
            </fieldset>
            {impact && (
              <div className="merge-impact">
                <strong>
                  将更新 {impact.episodes.length} 集、{impact.dialogue_count}{" "}
                  句对白
                </strong>
                {impact.episodes.map((e) => (
                  <p key={e.episode_id}>
                    第 {e.episode_no} 集 · {e.dialogue_count} 句
                  </p>
                ))}
              </div>
            )}
            {error && (
              <p className="error" role="alert">
                {error}
              </p>
            )}
            <div className="dialog-actions">
              <Button
                variant="outline"
                onClick={() => setMerging(false)}
                disabled={busy}
              >
                取消
              </Button>
              <Button
                disabled={busy || !sources.size}
                onClick={async () => {
                  setBusy(true);
                  setError("");
                  try {
                    const body = {
                      target_id: target,
                      source_ids: [...sources],
                    };
                    if (!impact) {
                      setImpact(
                        await api(
                          `/projects/${project.id}/character-merges/preview`,
                          { method: "POST", body },
                        ),
                      );
                    } else {
                      await api(`/projects/${project.id}/character-merges`, {
                        method: "POST",
                        body: { ...body, preview_token: impact.preview_token },
                      });
                      await client.invalidateQueries();
                      setMerging(false);
                      setSelected(target);
                    }
                  } catch (e) {
                    setError((e as Error).message);
                    setImpact(null);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {busy ? "处理中…" : impact ? "确认合并" : "查看合并影响"}
              </Button>
            </div>
          </div>
        </Dialog>
      )}
    </>
  );
}
function ActivityRows({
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
export function ProjectActivity() {
  const { project } = useOutletContext<Overview>();
  const query = useQuery({
    queryKey: ["project-activity", project.id],
    queryFn: () =>
      api<{ items: Activity[] }>(`/projects/${project.id}/activity`),
    refetchInterval: 5000,
  });
  return (
    <section className="product-card">
      <div className="card-heading">
        <h2>项目任务与最近修改</h2>
      </div>
      <ErrorBanner error={query.error} retry={() => void query.refetch()} />
      {query.isPending ? (
        <Loading />
      ) : query.data?.items.length ? (
        <ActivityRows rows={query.data.items} projectId={project.id} />
      ) : (
        <Empty title="尚无处理记录" />
      )}
    </section>
  );
}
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
export function AccountSettings({
  user,
}: {
  user: { id: string; email: string };
}) {
  const [prefs, setPrefs] = useState(() => readPreferences(user.id)),
    [saved, setSaved] = useState(false),
    [error, setError] = useState("");
  return (
    <main className="product-page form-page">
      <div className="product-heading">
        <div>
          <h1>设置</h1>
          <p>账号信息与本机工作偏好。</p>
        </div>
      </div>
      <section className="product-card project-form">
        <h2>账号</h2>
        <label>
          登录邮箱
          <input value={user.email} readOnly />
        </label>
        <p className="muted">素材、剧本与项目按当前账号保存。</p>
      </section>
      <form
        className="product-card project-form"
        onSubmit={(e) => {
          e.preventDefault();
          try {
            localStorage.setItem(
              `preferences:${user.id}`,
              JSON.stringify(prefs),
            );
            setSaved(true);
            setError("");
          } catch {
            setError("本机无法保存偏好，请检查浏览器存储空间。");
          }
        }}
      >
        <h2>工作偏好</h2>
        <label>
          默认导出格式
          <select
            value={prefs.exportFormat}
            onChange={(e) => {
              setPrefs({
                ...prefs,
                exportFormat: e.target.value as Preferences["exportFormat"],
              });
              setSaved(false);
            }}
          >
            <option value="docx">Word 剧本</option>
            <option value="json">JSON</option>
            <option value="txt">纯文本</option>
            <option value="srt">字幕 ZIP</option>
          </select>
        </label>
        <label className="check-row">
          <input
            type="checkbox"
            checked={prefs.follow}
            onChange={(e) => {
              setPrefs({ ...prefs, follow: e.target.checked });
              setSaved(false);
            }}
          />
          播放时自动跟随当前条目
        </label>
        <p className="muted">偏好保存在此浏览器，按当前账号区分。</p>
        <Button type="submit">保存偏好</Button>
        {saved && <p role="status">已保存</p>}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </form>
      <section className="product-card project-form">
        <h2>帮助</h2>
        <Link className="text-link" to="/guide">
          <BookOpen size={16} />
          查看使用指南
          <ArrowRight size={14} />
        </Link>
      </section>
    </main>
  );
}

function DeleteEpisodeControl({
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
