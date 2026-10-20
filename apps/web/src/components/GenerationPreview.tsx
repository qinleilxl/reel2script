import { useState } from "react";
import {
  ChevronDown,
  ChevronUp,
  CircleCheck,
  LoaderCircle,
  ScanText,
  Play,
  TriangleAlert,
} from "lucide-react";
import type {
  GenerationSnapshot,
  PreviewSegment,
} from "../hooks/useGenerationPreview";
import { timecode, screenplayDeliverySuffix } from "../lib/types";
import { Button } from "./ui/button";

export function GenerationPreview({
  snapshot,
  connection,
  activeIds = [],
  episodeNo,
  onSeek,
  onDetails,
}: {
  snapshot: GenerationSnapshot | null;
  connection: string;
  activeIds?: string[];
  episodeNo: number;
  onSeek: (segment: { id: string; start_ms: number; end_ms: number }) => void;
  onDetails?: () => void;
}) {
  const [expanded, setExpanded] = useState(true);
  const preview = snapshot?.preview;
  const failed = snapshot?.terminal && snapshot.state !== "ready";
  const done = snapshot?.state === "ready";
  const phase = preview?.phase;
  const lines = (preview?.segments ?? []).filter(
    (s) =>
      s.text?.trim() &&
      ["dialogue", "action", "narration"].includes(s.type ?? ""),
  );
  const names = new Map((preview?.characters ?? []).map((c) => [c.id, c.name]));
  const ready = new Set(preview?.timing_ready_ids ?? []);
  const phaseLabel = failed
    ? "生成中断 · 已收到的文字保留"
    : done
      ? "本次识读已完成"
      : phase === "aligning" || phase === "aligned"
        ? "正文已生成 · 正在对应字幕时间"
        : phase === "writing"
          ? "正在生成剧本"
          : snapshot?.state === "queued"
            ? "任务已排队"
            : "正在读取视频，等待首段文字";
  const textLine = (s: PreviewSegment) =>
    s.type === "action"
      ? `△${s.text}`
      : `${names.get(s.character_id ?? undefined) || (s.type === "narration" ? "旁白" : "人物待对应")}${s.type === "dialogue" ? screenplayDeliverySuffix(s.delivery) : "vo"}：${s.text}`;
  const sceneRows = preview?.scenes?.length
    ? preview.scenes
    : [{ id: undefined, heading: "正文生成中" }];
  return (
    <section
      className={`generation-preview ${failed ? "preview-failed" : ""}`}
      aria-label="剧本生成预览"
    >
      <header className="generation-preview-head">
        <div>
          {failed ? (
            <TriangleAlert size={17} />
          ) : done ? (
            <CircleCheck size={17} />
          ) : (
            <LoaderCircle size={17} className="spinning" />
          )}
          <div>
            <h2>{phaseLabel}</h2>
            <p>
              {connection === "reconnecting"
                ? "预览连接正在恢复，后台任务继续。无需重新生成。"
                : failed
                  ? (snapshot?.error?.message ??
                    "可以查看任务记录后重试，未发布不完整剧本。")
                  : done
                    ? "可查看当前稿，或打开任务记录核对处理结果。"
                    : "文字来自实时模型输出；时间和人物会继续更新，完成后可编辑与导出。"}
            </p>
          </div>
        </div>
        <div className="generation-preview-actions">
          {onDetails && (
            <Button variant="ghost" onClick={onDetails}>
              任务详情
            </Button>
          )}
          <button
            className="icon-button"
            aria-label={expanded ? "收起生成预览" : "展开生成预览"}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
          </button>
        </div>
      </header>
      <div className="generation-preview-meta" aria-live="polite">
        <span>
          {lines.length
            ? `已收到 ${lines.filter((s) => s.type === "dialogue").length} 段对白`
            : "已连接生成任务"}
        </span>
        {!!preview?.context_episode_numbers?.length && (
          <span>
            参考前文：
            {preview.context_episode_numbers.map((n) => `第${n}集`).join("、")}
          </span>
        )}
        {typeof preview?.processed_ms === "number" && (
          <span>
            字幕对时 {timecode(preview.processed_ms)} /{" "}
            {timecode(preview.duration_ms ?? 0)}
          </span>
        )}
      </div>
      {expanded &&
        (lines.length ? (
          <div className="generation-preview-body">
            <h1 className="screenplay-title">第{episodeNo}集</h1>
            {sceneRows.map((scene, i) => {
              const members = lines.filter(
                (s) => s.scene_id === scene.id || (!s.scene_id && i === 0),
              );
              if (!members.length) return null;
              const cast = [
                ...new Set(
                  members
                    .filter((s) => s.type === "dialogue")
                    .map((s) => names.get(s.character_id ?? undefined))
                    .filter(Boolean),
                ),
              ];
              return (
                <section
                  className="generation-preview-scene"
                  key={scene.id ?? i}
                >
                  <div className="scene-heading">
                    <h3>
                      {scene.display_heading ||
                        scene.heading ||
                        `${episodeNo}-${i + 1}、场景整理中`}
                    </h3>
                  </div>
                  {cast.length > 0 && (
                    <p className="scene-cast">人物：{cast.join("、")}</p>
                  )}
                  {members.map((s, index) => {
                    const timed =
                      !!s.id &&
                      (ready.has(s.id) || done) &&
                      Number.isInteger(s.start_ms) &&
                      Number.isInteger(s.end_ms) &&
                      s.end_ms! > s.start_ms!;
                    return (
                      <article
                        className={`generation-preview-row ${s.id && activeIds.includes(s.id) ? "is-active" : ""}`}
                        key={s.id ?? index}
                        data-text={s.text}
                      >
                        {timed ? (
                          <button
                            className="segment-time"
                            title="采样或模型估计时间，可在完成后修订"
                            onClick={() =>
                              onSeek({
                                id: s.id!,
                                start_ms: s.start_ms!,
                                end_ms: s.end_ms!,
                              })
                            }
                          >
                            {timecode(s.start_ms!)} <Play size={10} />
                          </button>
                        ) : (
                          <span className="preview-time-pending">待对时</span>
                        )}
                        <p>{textLine(s)}</p>
                        <span className="preview-line-state">
                          {timed ? "估计时间" : "生成中"}
                        </span>
                      </article>
                    );
                  })}
                </section>
              );
            })}
          </div>
        ) : (
          <div className="generation-waiting">
            <ScanText size={23} />
            <p>视频读取完成后，台词会逐段出现在这里。</p>
            <small>首次读取视频可能需要一段时间，任务状态会持续更新。</small>
          </div>
        ))}
    </section>
  );
}
