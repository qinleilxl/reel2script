import { Link, useOutletContext } from "react-router-dom";

import {
  ArrowRight,
  CheckCircle2,
  Clapperboard,
  FileText,
  Film,
  Plus,
  Users,
} from "lucide-react";

import { Button } from "../../components/ui/button";

import { dateLabel, type Overview } from "../../lib/product";
import {
  ActivityRows,
  Cover,
  Empty,
  EpisodeTable,
  RoleAvatar,
  Stats,
} from "./shared";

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
