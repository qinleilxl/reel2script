import { useEffect, useMemo, useRef, useState } from "react";

import type { Script, Segment } from "../../lib/types";

import { deliverySuffix, timecode } from "../../lib/types";

import { State } from "../../pages/product/shared";
import { Thumbnail, type Thumbnails } from "./Timeline";

export function DialogueList({
  rows,
  script,
  selected,
  active,
  thumbnails,
  onSelect,
  follow,
  paused,
  onUserScroll,
  onResume,
  textDifferenceIds,
}: {
  rows: Segment[];
  script: Script;
  selected: string | null;
  active: string[];
  thumbnails?: Thumbnails;
  onSelect: (s: Segment) => void;
  follow: boolean;
  paused: boolean;
  onUserScroll: () => void;
  onResume: () => void;
  textDifferenceIds: ReadonlySet<string>;
}) {
  const container = useRef<HTMLDivElement>(null),
    heights = useRef(new Map<string, number>());
  const [scroll, setScroll] = useState(0),
    [height, setHeight] = useState(600),
    [measure, setMeasure] = useState(0);
  const offsets = useMemo(() => {
    const values = [0];
    for (const s of rows)
      values.push(
        values.at(-1)! +
          (heights.current.get(s.id) ??
            Math.max(70, Math.ceil(s.text.length / 22) * 23 + 26)),
      );
    return values;
  }, [rows, measure]);
  useEffect(() => {
    const node = container.current;
    if (!node) return;
    const observer = new ResizeObserver(() => setHeight(node.clientHeight));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  const observers = useRef(new Map<string, ResizeObserver>());
  useEffect(
    () => () => {
      observers.current.forEach((o) => o.disconnect());
    },
    [],
  );
  const measureRow = (id: string, node: HTMLDivElement | null) => {
    observers.current.get(id)?.disconnect();
    observers.current.delete(id);
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => {
      const value = Math.ceil(
        entry.borderBoxSize[0]?.blockSize ?? entry.contentRect.height,
      );
      if (heights.current.get(id) !== value) {
        heights.current.set(id, value);
        setMeasure((n) => n + 1);
      }
    });
    observer.observe(node);
    observers.current.set(id, observer);
  };
  const visibleStart = Math.max(
    0,
    offsets.findIndex((value) => value > scroll) - 2,
  );
  let visibleEnd = offsets.findIndex((value) => value > scroll + height + 300);
  if (visibleEnd < 0) visibleEnd = rows.length;
  visibleEnd = Math.min(rows.length, Math.max(visibleStart + 8, visibleEnd));
  useEffect(() => {
    const node = container.current;
    if (!node || paused) return;
    const target = follow ? active[0] : selected;
    if (!target) return;
    const index = rows.findIndex((s) => s.id === target);
    if (index < 0) return;
    const top = offsets[index],
      bottom = offsets[index + 1];
    if (
      top < node.scrollTop + 40 ||
      bottom > node.scrollTop + node.clientHeight - 25
    ) {
      node.scrollTo({ top: Math.max(0, top - node.clientHeight * 0.25) });
      setScroll(Math.max(0, top - node.clientHeight * 0.25));
    }
  }, [active.join(","), selected, follow, paused, rows, offsets]);
  const names = new Map(script.characters.map((c) => [c.id, c.name]));
  const scenes = new Map(script.scenes.map((s) => [s.id, s]));
  return (
    <div className="dialogue-list-shell">
      {(!follow || paused) && (
        <button className="resume-follow" onClick={onResume}>
          恢复播放跟随
        </button>
      )}
      <div className="dialogue-table-head" aria-hidden="true">
        <span>#</span>
        <span>时间段</span>
        <span>预览帧</span>
        <span>台词内容</span>
        <span>角色</span>
        <span>状态</span>
      </div>
      <div
        className="dialogue-scroll"
        ref={container}
        onScroll={(e) => setScroll(e.currentTarget.scrollTop)}
        onWheel={onUserScroll}
        onTouchMove={onUserScroll}
        role="list"
        aria-label="剧本条目"
      >
        <div
          style={{
            paddingTop: offsets[visibleStart],
            paddingBottom: offsets.at(-1)! - offsets[visibleEnd],
          }}
        >
          {rows.slice(visibleStart, visibleEnd).map((s, i) => {
            const index = visibleStart + i;
            return (
              <div
                key={s.id}
                ref={(node) => measureRow(s.id, node)}
                className={`dialogue-row ${selected === s.id ? "selected" : ""} ${active.includes(s.id) ? "is-active" : ""} ${s.type !== "dialogue" ? "is-action" : ""}`}
                data-segment-id={s.id}
                role="listitem"
              >
                <button
                  className="dialogue-row-button"
                  onClick={() => onSelect(s)}
                >
                  <span className="dialogue-index">{index + 1}</span>
                  <span className="dialogue-time">
                    {timecode(s.start_ms).slice(0, 8)}
                    <small>{timecode(s.end_ms).slice(0, 8)}</small>
                  </span>
                  <Thumbnail data={thumbnails} at={s.start_ms} />
                  <span className="dialogue-text">
                    {index === 0 || rows[index - 1]?.scene_id !== s.scene_id ? (
                      <small className="scene-group-label">
                        {scenes.get(s.scene_id)?.heading || "场次待确认"}
                      </small>
                    ) : null}
                    {s.type === "action"
                      ? "△ "
                      : s.type === "narration"
                        ? "旁白："
                        : ""}
                    {s.text}
                    {textDifferenceIds.has(s.id) && (
                      <small className="subtitle-text-hint">
                        字幕用字有差异
                      </small>
                    )}
                  </span>
                  <span className="dialogue-role">
                    {s.type === "dialogue"
                      ? (names.get(s.character_id ?? "") ?? "未知人物") +
                        deliverySuffix(s.delivery)
                      : s.type === "action"
                        ? "动作"
                        : "旁白"}
                  </span>
                  <span className="dialogue-state">
                    {s.verification.status === "human_verified" ? (
                      <State tone="ready">人工确认</State>
                    ) : (s.type === "dialogue" &&
                        (!s.character_id || s.delivery === "unknown")) ||
                      s.verification.requires_human_review ? (
                      <State tone="warning">待确认</State>
                    ) : s.verification.reasons.some(
                        (r) => r.startsWith("manual") || r.startsWith("user"),
                      ) ? (
                      <State>已修改</State>
                    ) : (
                      <State>未校对</State>
                    )}
                  </span>
                </button>
              </div>
            );
          })}
        </div>
        {!rows.length && (
          <div className="empty-state">
            <p>没有匹配的条目</p>
          </div>
        )}
      </div>
    </div>
  );
}
