export type SeriesItem = {
  episode_id: string;
  episode_no: number;
  title: string;
  state: string;
  job_id?: string;
  current_script_id?: string;
  error?: { message: string } | null;
};
export type SeriesBatch = {
  id: string;
  project_id: string;
  state: string;
  items: SeriesItem[];
  max_parallel: number;
  quality: "fast" | "balanced" | "accurate";
};
export type ScriptBook = {
  project_id: string;
  name: string;
  episodes: {
    episode_id: string;
    episode_no: number;
    title: string;
    current_script_id: string | null;
    revision: number | null;
  }[];
};
export const itemState = (state: string) =>
  ({
    waiting_upload: "等待视频",
    queued: "等待生成",
    generating: "正在生成",
    ready: "已完成",
    skipped: "保留已有剧本",
    failed: "失败",
    cancelled: "已取消",
  })[state] ?? state;
