import { useQuery } from "@tanstack/react-query";
import { api } from "./api/client";
import type { Project } from "./library";
import type { Episode, Screenplay } from "./types";
export type ProjectSummary = Project & {
  episode_count: number;
  generated_count: number;
  reviewed_count: number;
  processing_count: number;
  failed_count: number;
  dialogue_count: number;
  character_count: number;
  status: "draft" | "processing" | "review" | "completed";
};
export type EpisodeSummary = Episode & {
  project_id: string;
  revision: number | null;
  dialogue_count: number | null;
  pending_count: number | null;
  confirmed_count: number | null;
  filename: string | null;
  source: "link" | "upload" | null;
  status_label: string;
  status_tone: string;
  edit_locked: boolean;
  latest_generation: {
    id: string;
    state: string;
    stage: string | null;
    error: { code: string; message: string } | null;
  } | null;
};
export type Paged<T> = {
  items: T[];
  total: number;
  page: number;
  page_size: number;
};
export type Role = {
  id: string;
  name: string;
  aliases: string[];
  description: string;
  role_type: string;
  status: "candidate" | "confirmed";
  source_type: string;
  avatar_asset_id: string | null;
  revision: number;
  updated_at: string | null;
  dialogue_count: number;
  episode_count: number;
  episodes: {
    episode_id: string;
    episode_no: number;
    title: string;
    dialogue_count: number;
  }[];
};
export type Activity = {
  id: string;
  type: string;
  episode_no: number | null;
  episode_id: string | null;
  title: string;
  state: string;
  stage: string | null;
  at: string;
  error: { message: string; code: string } | null;
};
export type Overview = {
  project: ProjectSummary;
  episodes: EpisodeSummary[];
  characters: Role[];
  activity: Activity[];
  resume_episode_id: string | null;
};
export const useOverview = (id: string) =>
  useQuery({
    queryKey: ["overview", id],
    queryFn: () => api<Overview>(`/projects/${id}/overview`),
    refetchInterval: (q) => q.state.data?.project.processing_count ? 15000 : false,
  });
export const useRoles = (id: string) =>
  useQuery({
    queryKey: ["characters", id],
    queryFn: () =>
      api<{
        items: Role[];
        stats: {
          total: number;
          confirmed: number;
          candidate: number;
          referenced: number;
        };
      }>(`/projects/${id}/characters`),
  });
export const editorUrl = (projectId: string, episodeId: string) =>
  `/projects/${projectId}/episodes/${episodeId}/editor`;
export const projectStatus = {
  draft: "待添加 / 生成",
  processing: "处理中",
  review: "待校对",
  completed: "已完成",
};
export const dateLabel = (value?: string | null) =>
  value
    ? new Date(value).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "—";
export const roleTypes: Record<string, string> = {
  unspecified: "未设置类型",
  lead: "主角",
  supporting: "配角",
  extra: "其他角色",
  narrator: "旁白",
};
export type ExportPreview = {
  preview_text: string;
  exportable_count: number;
  selected_count: number;
  available_count: number;
  omitted_count: number;
  included_count: number;
  input_token: string;
  missing: { episode_id: string; episode_no: number; title: string }[];
  episodes: {
    episode_id: string;
    episode_no: number;
    title: string;
    screenplay: Screenplay;
  }[];
};
export type Preferences = {
  exportFormat: "docx" | "json" | "txt" | "srt";
  follow: boolean;
};
export function readPreferences(userId: string): Preferences {
  try {
    const value = JSON.parse(
      localStorage.getItem(`preferences:${userId}`) ?? "{}",
    );
    return {
      exportFormat: ["docx", "json", "txt", "srt"].includes(value.exportFormat)
        ? value.exportFormat
        : "docx",
      follow: value.follow !== false,
    };
  } catch {
    return { exportFormat: "docx", follow: true };
  }
}
