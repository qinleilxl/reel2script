import { OperationsStatus } from "../../components/OperationsStatus";

import { useOutletContext } from "react-router-dom";

import { useQuery } from "@tanstack/react-query";

import { api } from "../../lib/api/client";

import { ErrorBanner } from "../Library";

import { terminal } from "../../lib/types";

import { type Activity, type Overview } from "../../lib/product";
import { ActivityRows, Empty, Loading } from "./shared";

export function ProjectActivity() {
  const { project } = useOutletContext<Overview>();
  const query = useQuery({
    queryKey: ["project-activity", project.id],
    queryFn: () =>
      api<{ items: Activity[] }>(`/projects/${project.id}/activity`),
    refetchInterval: (q) =>
      q.state.data?.items.some(
        (e) => e.type !== "edit" && e.type !== "role" && !terminal(e.state),
      )
        ? 5000
        : false,
  });
  return (
    <section className="product-card">
      <div className="card-heading">
        <h2>项目任务与最近修改</h2>
      </div>
      <OperationsStatus />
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
