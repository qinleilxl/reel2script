import { Link, NavLink, Outlet, useParams } from "react-router-dom";

import { BookOpen, Pencil, Plus } from "lucide-react";

import { Button } from "../../components/ui/button";

import { ErrorBanner } from "../Library";

import { editorUrl, useOverview } from "../../lib/product";
import { Loading } from "./shared";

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
