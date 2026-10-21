import { useState } from "react";

import { Link, useOutletContext, useSearchParams } from "react-router-dom";

import { useQueryClient } from "@tanstack/react-query";

import {
  CheckCircle2,
  ChevronRight,
  FileText,
  Plus,
  Search,
  Users,
} from "lucide-react";

import { api } from "../../lib/api/client";

import { Button } from "../../components/ui/button";

import { Dialog } from "../../components/ui/dialog";

import { ImagePicker } from "../../components/ImagePicker";

import { ErrorBanner } from "../Library";

import {
  editorUrl,
  roleTypes,
  useRoles,
  type Overview,
  type Role,
} from "../../lib/product";
import { Empty, Loading, RoleAvatar, State, Stats } from "./shared";

export function RoleForm({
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
