import type { components } from "./api/schema";
export type Script = components["schemas"]["CurrentScriptOutput"];
export type Screenplay = components["schemas"]["Screenplay"];
export type Segment = components["schemas"]["CurrentSegment"];
export type Delivery = "spoken" | "inner_monologue" | "voice_over" | "unknown";
export const deliveryOptions: { value: Delivery; label: string }[] = [
  { value: "spoken", label: "普通对白" },
  { value: "inner_monologue", label: "内心 OS" },
  { value: "voice_over", label: "画外音 VO" },
  { value: "unknown", label: "发声方式待确认" },
];
export const deliverySuffix = (delivery?: string) =>
  (
    ({
      inner_monologue: "（内心OS）",
      voice_over: "（画外音VO）",
      unknown: "（发声方式待确认）",
    }) as Record<string, string>
  )[delivery ?? ""] ?? "";
export const screenplayDeliverySuffix = (delivery?: string) =>
  delivery === "inner_monologue"
    ? "os"
    : delivery === "voice_over"
      ? "vo"
      : delivery === "unknown"
        ? "（发声方式待确认）"
        : "";
export type Issue =
  components["schemas"]["CurrentScriptOutput"]["review_issues"][number];
export type Evidence = components["schemas"]["Evidence"];
export type Episode = components["schemas"]["EpisodeOutput"];
export type Job = {
  job_id: string;
  run_id: string;
  state: string;
  kind: string;
  current_stage: string | null;
  error?: { message: string; code: string };
  cancel_requested?: boolean;
  stages?: { key: string; status: string; attempt: number }[];
  usages?: {
    model: string;
    stage: string;
    request_id: string | null;
    usage: unknown;
    elapsed_ms: number;
    estimated_cost_cny: number | null;
  }[];
  cost_cny?: number | null;
  result_current_script_id?: string;
  result_revision?: number;
};
export const terminal = (state: string) =>
  [
    "ready",
    "ready_auto",
    "ready_with_issues",
    "failed",
    "cancelled",
    "blocked",
  ].includes(state);
export const timecode = (ms: number) =>
  `${String(Math.floor(ms / 60000)).padStart(2, "0")}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}.${String(Math.floor(ms % 1000)).padStart(3, "0")}`;
export const statusNames: Record<string, string> = {
  auto_verified: "自动通过",
  auto_corrected: "自动修正",
  needs_review: "待复核",
  unverified: "未验证",
  human_verified: "人工确认",
};
export const issueNames: Record<string, string> = {
  dialogue_text_mismatch: "原声文字分歧",
  subtitle_audio_mismatch: "字幕与原声不一致",
  possibly_missing_in_omni: "初稿可能漏句",
  possible_missing_dialogue: "疑似未覆盖语音",
  unsupported_dialogue: "对白缺少原声支持",
  no_audio_dialogue: "无音轨对白",
  overlapping_speakers_unknown: "重叠说话 / 人物不明",
  unknown_character: "说话人物待确认",
  high_risk_visual: "重要动作待核实",
  blind_audit_sample: "自动通过抽检",
  model_uncertainty: "模型明确不确定",
  split_sentence_timing_estimated: "分句时间待校准",
  visual_evidence_missing: "动作缺少画面支持",
  model_timing_out_of_bounds: "片尾时间超出视频边界，内容待复核",
  speaker_boundary_review: "拆句后的说话人和时间待复核",
  asr_merged_speaker_turns: "ASR 合并了多个人物轮次",
};
export const stageNames: Record<string, string> = {
  queued: "等待处理",
  preparing: "准备视频",
  transferring: "导入视频",
  analyzing_omni: "识读字幕与画面",
  transcribing_asr: "独立原声转写",
  vad_coverage: "检查语音覆盖",
  detecting_subtitles: "检测与提取字幕",
  verifying: "历史自动校验",
  mapping_subtitles: "对应字幕时间",
  secondary_review: "独立视觉复核",
  exporting: "生成交付文件",
  ready: "已就绪",
  ready_auto: "历史剧本已就绪",
  ready_with_issues: "历史剧本已就绪",
  failed: "处理失败",
  cancelled: "已取消",
  blocked: "缺少必要配置",
};
