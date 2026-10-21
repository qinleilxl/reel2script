import { useState } from "react";

import { Film, ZoomIn, ZoomOut } from "lucide-react";

import type { Segment } from "../../lib/types";

import { timecode } from "../../lib/types";

export type Frame = {
  time_ms: number;
  x: number;
  y: number;
  width: number;
  height: number;
};

export type Thumbnails = {
  state: string;
  sprite_asset_id?: string;
  sprite_width?: number;
  sprite_height?: number;
  frames: Frame[];
  job_id?: string;
};

export function Thumbnail({
  data,
  at,
  width = 64,
}: {
  data?: Thumbnails;
  at: number;
  width?: number;
}) {
  const frame = data?.frames.reduce<Frame | undefined>(
    (best, item) =>
      !best || Math.abs(item.time_ms - at) < Math.abs(best.time_ms - at)
        ? item
        : best,
    undefined,
  );
  if (!frame || !data?.sprite_asset_id)
    return (
      <span
        className="frame-placeholder"
        style={{ width, height: width * 0.625 }}
      >
        <Film size={15} />
      </span>
    );
  const scale = width / frame.width;
  return (
    <span
      className="video-frame"
      role="img"
      aria-label={`视频 ${timecode(frame.time_ms)} 预览帧`}
      style={{
        width,
        height: frame.height * scale,
        backgroundImage: `url(/api/v1/images/${data.sprite_asset_id})`,
        backgroundPosition: `${-frame.x * scale}px ${-frame.y * scale}px`,
        backgroundSize: `${data.sprite_width! * scale}px ${data.sprite_height! * scale}px`,
      }}
    />
  );
}

export function Timeline({
  data,
  duration,
  clock,
  segments,
  onSeek,
}: {
  data?: Thumbnails;
  duration: number;
  clock: number;
  segments: Segment[];
  onSeek: (ms: number) => void;
}) {
  const [zoom, setZoom] = useState(1);
  return (
    <section className="studio-timeline product-card">
      <div className="card-heading">
        <h2>
          视频时间轴 <small>本集专属</small>
        </h2>
        <div className="timeline-zoom">
          <button
            aria-label="缩小时间轴"
            onClick={() => setZoom(Math.max(1, zoom - 1))}
          >
            <ZoomOut size={15} />
          </button>
          <input
            aria-label="时间轴缩放"
            type="range"
            min={1}
            max={5}
            value={zoom}
            onChange={(e) => setZoom(Number(e.target.value))}
          />
          <button
            aria-label="放大时间轴"
            onClick={() => setZoom(Math.min(5, zoom + 1))}
          >
            <ZoomIn size={15} />
          </button>
        </div>
      </div>
      <div className="timeline-scroll">
        <div
          className="timeline-track"
          style={{ width: `${zoom * 100}%` }}
          role="slider"
          tabIndex={0}
          aria-label="视频定位"
          aria-valuemin={0}
          aria-valuemax={duration}
          aria-valuenow={clock}
          onKeyDown={(e) => {
            if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
              e.preventDefault();
              onSeek(
                Math.max(
                  0,
                  Math.min(
                    duration - 1,
                    clock + (e.key === "ArrowRight" ? 1000 : -1000),
                  ),
                ),
              );
            }
          }}
          onClick={(e) => {
            const rect = e.currentTarget.getBoundingClientRect();
            onSeek(
              Math.max(
                0,
                Math.min(
                  duration - 1,
                  Math.round(((e.clientX - rect.left) / rect.width) * duration),
                ),
              ),
            );
          }}
        >
          <div className="timeline-frames">
            {Array.from({ length: 12 * zoom }, (_, i) => (
              <Thumbnail
                key={i}
                data={data}
                at={Math.round((i / (12 * zoom)) * duration)}
                width={80}
              />
            ))}
          </div>
          <div className="timeline-intervals">
            {segments
              .filter((s) => s.type === "dialogue")
              .map((s) => (
                <i
                  key={s.id}
                  style={{
                    left: `${(s.start_ms / duration) * 100}%`,
                    width: `${((s.end_ms - s.start_ms) / duration) * 100}%`,
                  }}
                />
              ))}
          </div>
          <span
            className="timeline-playhead"
            style={{ left: `${(clock / duration) * 100}%` }}
          />
          <div className="timeline-ticks">
            {Array.from({ length: 7 * zoom }, (_, i) => (
              <small key={i}>
                {timecode(Math.round((i / (7 * zoom - 1)) * duration)).slice(
                  0,
                  5,
                )}
              </small>
            ))}
          </div>
        </div>
      </div>
      {!data?.frames.length && (
        <p className="timeline-note">
          {data?.state === "failed"
            ? "预览帧准备失败，仍可通过时间轴定位。"
            : "正在准备视频预览帧；时间定位可继续使用。"}
        </p>
      )}
    </section>
  );
}
