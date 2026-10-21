import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api/client";

type Operations = {
  active: number;
  oldest_queued_seconds: number | null;
  failed_cleanups: number;
  disk_free_bytes: number;
  budget: {
    mode: string;
    estimated_spent_cny: string;
    held_cny: string;
    unknown_calls: number;
  };
  alerts: { code: string; message: string }[];
};
export function OperationsStatus() {
  const query = useQuery({
    queryKey: ["operations-status"],
    queryFn: () => api<Operations>("/operations/status"),
    refetchInterval: (q) => (q.state.data?.active ? 15000 : false),
  });
  if (query.isPending) return <p role="status">正在读取运行状况…</p>;
  if (query.isError)
    return (
      <p role="status">
        运行状况暂不可用，任务记录仍可查看。
        <button className="text-link" onClick={() => void query.refetch()}>
          重试
        </button>
      </p>
    );
  const data = query.data;
  return (
    <section className="operations-status" aria-label="账户运行状况">
      <p>
        当前账户：{data.active} 个处理中任务 · 最早排队{" "}
        {data.oldest_queued_seconds === null
          ? "—"
          : `${Math.round(data.oldest_queued_seconds)} 秒`}{" "}
        · 可用空间 {(data.disk_free_bytes / 1024 ** 3).toFixed(1)} GiB
      </p>
      <p className="muted">
        模型费用为估计值；
        {data.budget.mode === "enforce"
          ? "已启用调用前预算拦截"
          : "当前仅记录费用"}
        。
        {data.budget.unknown_calls
          ? `有 ${data.budget.unknown_calls} 次费用尚未确认。`
          : ""}
      </p>
      {data.alerts.map((alert) => (
        <p role="status" key={alert.code}>
          {alert.message}
        </p>
      ))}
    </section>
  );
}
