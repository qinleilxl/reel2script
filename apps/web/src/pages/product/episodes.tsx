import { useState } from "react";

import { Link, useNavigate, useOutletContext } from "react-router-dom";

import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Plus, Search, Upload } from "lucide-react";

import { api } from "../../lib/api/client";

import { Button } from "../../components/ui/button";

import { Dialog } from "../../components/ui/dialog";

import { ErrorBanner } from "../Library";

import {
  type EpisodeSummary,
  type Overview,
  type Paged,
} from "../../lib/product";
import { Empty, EpisodeTable, Loading, Pagination } from "./shared";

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
    refetchInterval: (q) =>
      q.state.data?.items.some((e) => e.status_tone === "working")
        ? 5000
        : false,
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
