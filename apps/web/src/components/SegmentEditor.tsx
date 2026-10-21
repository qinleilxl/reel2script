import { applyScriptDelta, type ScriptDelta } from "../lib/current-draft";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Clock3,
  GitMerge,
  Plus,
  Save,
  Scissors,
  Trash2,
} from "lucide-react";
import { api } from "../lib/api/client";
import { Button } from "./ui/button";
import type { Script, Segment } from "../lib/types";
import type { Role } from "../lib/product";
import { timecode, deliveryOptions, type Delivery } from "../lib/types";
import {
  subtitleTextDifferences,
  applyCaptionSuggestion,
} from "../lib/subtitle-text";
export type SaveState = "saved" | "dirty" | "saving" | "error" | "invalid";
export function SegmentEditor({
  script,
  segment,
  roles,
  clock,
  disabled = false,
  onChanged,
  onSeek,
  onPrevious,
  onNext,
  onMerge,
  onDelete,
  onRegenerate,
  onSaveState,
  saveActionRef,
}: {
  script: Script;
  segment: Segment;
  roles: Role[];
  clock: number;
  disabled?: boolean;
  onChanged: (result: Script, before: Script) => void;
  onSeek: (ms: number) => void;
  onPrevious: () => void;
  onNext: () => void;
  onMerge?: () => void;
  onDelete: () => void;
  onRegenerate: () => void;
  onSaveState: (state: SaveState) => void;
  saveActionRef: { current: (() => Promise<boolean>) | null };
}) {
  const scene = script.scenes.find((item) => item.id === segment.scene_id)!;
  const [text, setText] = useState(segment.text),
    [start, setStart] = useState(String(segment.start_ms)),
    [end, setEnd] = useState(String(segment.end_ms)),
    [character, setCharacter] = useState(segment.character_id ?? ""),
    [delivery, setDelivery] = useState<Delivery>(segment.delivery ?? "spoken"),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [composing, setComposing] = useState(false),
    [showSplit, setShowSplit] = useState(false),
    [splitAt, setSplitAt] = useState(0),
    [splitTime, setSplitTime] = useState(
      Math.round((segment.start_ms + segment.end_ms) / 2),
    ),
    [second, setSecond] = useState(segment.character_id ?? ""),
    [firstDelivery, setFirstDelivery] = useState<Delivery>(
      segment.delivery ?? "spoken",
    ),
    [secondDelivery, setSecondDelivery] = useState<Delivery>(
      segment.delivery ?? "spoken",
    ),
    [showAction, setShowAction] = useState(false),
    [actionText, setActionText] = useState(""),
    [actionStart, setActionStart] = useState(String(segment.start_ms)),
    [actionEnd, setActionEnd] = useState(String(segment.end_ms)),
    [sceneHeading, setSceneHeading] = useState(scene.heading),
    [sceneStart, setSceneStart] = useState(String(scene.start_ms)),
    [sceneEnd, setSceneEnd] = useState(String(scene.end_ms));
  const latest = useRef({
    script,
    segment,
    text,
    start,
    end,
    character,
    delivery,
    disabled,
    composing,
    sceneHeading,
    sceneStart,
    sceneEnd,
  });
  latest.current = {
    script,
    segment,
    text,
    start,
    end,
    character,
    delivery,
    disabled,
    composing,
    sceneHeading,
    sceneStart,
    sceneEnd,
  };
  const saveRequest = useRef({ fingerprint: "", key: "" });
  const saving = useRef<Promise<boolean> | null>(null),
    mounted = useRef(true),
    saveFunction = useRef<() => Promise<boolean>>(() => Promise.resolve(true));
  const dirty =
    text !== segment.text ||
    start !== String(segment.start_ms) ||
    end !== String(segment.end_ms) ||
    character !== (segment.character_id ?? "") ||
    delivery !== (segment.delivery ?? "spoken") ||
    sceneHeading !== scene.heading ||
    sceneStart !== String(scene.start_ms) ||
    sceneEnd !== String(scene.end_ms);
  const valid =
    !!text.trim() &&
    /^\d+$/.test(start) &&
    /^\d+$/.test(end) &&
    Number(start) < Number(end) &&
    Number(end) <= script.duration_ms &&
    !!sceneHeading.trim() &&
    /^\d+$/.test(sceneStart) &&
    /^\d+$/.test(sceneEnd) &&
    Number(sceneStart) < Number(sceneEnd) &&
    Number(sceneEnd) <= script.duration_ms;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  useEffect(() => {
    if (!dirty && !busy) {
      setText(segment.text);
      setStart(String(segment.start_ms));
      setEnd(String(segment.end_ms));
      setCharacter(segment.character_id ?? "");
      setDelivery(segment.delivery ?? "spoken");
    }
  }, [segment.id]);
  async function save(confirm = false): Promise<boolean> {
    if (saving.current) {
      if (!(await saving.current)) return false;
      if (confirm) return save(true);
      return true;
    }
    const v = latest.current;
    const currentScene = v.script.scenes.find(
      (item) => item.id === v.segment.scene_id,
    )!;
    if (v.disabled || v.composing) return false;
    if (
      !v.text.trim() ||
      !/^\d+$/.test(v.start) ||
      !/^\d+$/.test(v.end) ||
      Number(v.start) >= Number(v.end) ||
      Number(v.end) > v.script.duration_ms ||
      !v.sceneHeading.trim() ||
      !/^\d+$/.test(v.sceneStart) ||
      !/^\d+$/.test(v.sceneEnd) ||
      Number(v.sceneStart) >= Number(v.sceneEnd) ||
      Number(v.sceneEnd) > v.script.duration_ms
    ) {
      setError("请输入非空文字和视频时长内有效的起止时间。");
      onSaveState("invalid");
      return false;
    }
    const changed =
      v.text !== v.segment.text ||
      v.start !== String(v.segment.start_ms) ||
      v.end !== String(v.segment.end_ms) ||
      v.character !== (v.segment.character_id ?? "") ||
      v.delivery !== (v.segment.delivery ?? "spoken") ||
      v.sceneHeading !== currentScene.heading ||
      v.sceneStart !== String(currentScene.start_ms) ||
      v.sceneEnd !== String(currentScene.end_ms);
    if (!changed && !confirm) return true;
    setBusy(true);
    setError("");
    onSaveState("saving");
    const operation = (async () => {
      try {
        const savePath = `/episodes/${v.script.episode_id}/segments/${v.segment.id}?response_mode=delta`;
        const saveBody = {
          expected_revision: v.script.revision,
          text: v.text,
          character_id: v.character || null,
          ...(v.segment.type === "dialogue" ? { delivery: v.delivery } : {}),
          start_ms: Number(v.start),
          end_ms: Number(v.end),
          confirm,
          ...(v.sceneHeading !== currentScene.heading ||
          v.sceneStart !== String(currentScene.start_ms) ||
          v.sceneEnd !== String(currentScene.end_ms)
            ? {
                scene: {
                  heading: v.sceneHeading.trim(),
                  summary: currentScene.summary,
                  start_ms: Number(v.sceneStart),
                  end_ms: Number(v.sceneEnd),
                },
              }
            : {}),
        };
        const fingerprint = JSON.stringify([savePath, saveBody]);
        if (saveRequest.current.fingerprint !== fingerprint)
          saveRequest.current = { fingerprint, key: crypto.randomUUID() };
        const mutation = await api<Script | ScriptDelta>(savePath, {
          method: "PATCH",
          body: saveBody,
          key: saveRequest.current.key,
        });
        const result = applyScriptDelta(v.script, mutation);
        const updatedSegment = result.segments.find(
          (item) => item.id === v.segment.id,
        );
        const updatedScene = result.scenes.find(
          (item) => item.id === v.segment.scene_id,
        )!;
        if (updatedSegment) {
          const active = latest.current;
          const normalized = {
            ...active,
            script: result,
            segment: updatedSegment,
            text: active.text === v.text ? updatedSegment.text : active.text,
            start:
              active.start === v.start
                ? String(updatedSegment.start_ms)
                : active.start,
            end:
              active.end === v.end ? String(updatedSegment.end_ms) : active.end,
            character:
              active.character === v.character
                ? (updatedSegment.character_id ?? "")
                : active.character,
            delivery:
              active.delivery === v.delivery
                ? updatedSegment.delivery
                : active.delivery,
            sceneHeading:
              active.sceneHeading === v.sceneHeading
                ? updatedScene.heading
                : active.sceneHeading,
            sceneStart:
              active.sceneStart === v.sceneStart
                ? String(updatedScene.start_ms)
                : active.sceneStart,
            sceneEnd:
              active.sceneEnd === v.sceneEnd
                ? String(updatedScene.end_ms)
                : active.sceneEnd,
          };
          latest.current = normalized;
          setText(normalized.text);
          setStart(normalized.start);
          setEnd(normalized.end);
          setCharacter(normalized.character);
          setDelivery(normalized.delivery);
          setSceneHeading(normalized.sceneHeading);
          setSceneStart(normalized.sceneStart);
          setSceneEnd(normalized.sceneEnd);
        }
        onChanged(result, v.script);
        onSaveState("saved");
        return true;
      } catch (reason) {
        if (mounted.current) {
          setError((reason as Error).message);
          onSaveState("error");
        }
        return false;
      } finally {
        saving.current = null;
        if (mounted.current) setBusy(false);
      }
    })();
    saving.current = operation;
    return operation;
  }
  saveFunction.current = () => save(false);
  useEffect(() => {
    if (!dirty) return;
    if (!valid) {
      onSaveState("invalid");
      return;
    }
    onSaveState("dirty");
    if (composing || disabled || busy || error) return;
    const timer = window.setTimeout(() => void saveFunction.current(), 1000);
    return () => window.clearTimeout(timer);
  }, [
    text,
    start,
    end,
    character,
    delivery,
    sceneHeading,
    sceneStart,
    sceneEnd,
    composing,
    disabled,
    dirty,
    valid,
    busy,
    error,
  ]);
  useEffect(() => {
    if (busy) onSaveState("saving");
    else if (error) onSaveState("error");
    else if (dirty) onSaveState(valid ? "dirty" : "invalid");
    else if (showAction && actionText.trim()) onSaveState("dirty");
    else onSaveState("saved");
  }, [busy, error, dirty, valid, showAction, actionText, onSaveState]);
  useEffect(() => {
    saveActionRef.current = async () => {
      if (showAction && actionText.trim()) {
        setError("补充动作尚未保存，请先保存动作或取消补充。");
        return false;
      }
      if (saving.current && !(await saving.current)) return false;
      return saveFunction.current();
    };
    return () => {
      saveActionRef.current = null;
    };
  }, [saveActionRef, showAction, actionText]);
  const evidence = useMemo(() => {
    const ids = new Set(segment.evidence_ids);
    return script.evidence.filter((e) => ids.has(e.id));
  }, [script.evidence, segment.evidence_ids]);
  const textDifferences = useMemo(
    () => subtitleTextDifferences({ type: segment.type, text }, evidence),
    [segment.type, text, evidence],
  );
  return (
    <section className="current-editor" aria-label="当前条目详情">
      <div className="card-heading">
        <h2>当前条目详情</h2>
        <div className="editor-entry-nav">
          <button aria-label="上一条" onClick={onPrevious}>
            <ChevronLeft size={16} />
          </button>
          <button aria-label="下一条" onClick={onNext}>
            <ChevronRight size={16} />
          </button>
        </div>
      </div>
      <fieldset disabled={disabled}>
        <legend className="sr-only">编辑当前稿条目</legend>
        <div className="time-fields">
          <label>
            开始（毫秒）
            <input
              type="number"
              aria-label="开始（毫秒）"
              value={start}
              min={0}
              max={script.duration_ms - 1}
              onChange={(e) => setStart(e.target.value)}
            />
            <button onClick={() => setStart(String(clock))}>
              <Clock3 size={11} />
              当前时间
            </button>
          </label>
          <span>→</span>
          <label>
            结束（毫秒）
            <input
              type="number"
              aria-label="结束（毫秒）"
              value={end}
              min={1}
              max={script.duration_ms}
              onChange={(e) => setEnd(e.target.value)}
            />
            <button onClick={() => setEnd(String(clock))}>
              <Clock3 size={11} />
              当前时间
            </button>
          </label>
        </div>
        <label>
          条目内容
          <textarea
            aria-label="当前工作文字"
            value={text}
            rows={6}
            onChange={(e) => setText(e.target.value)}
            onCompositionStart={() => setComposing(true)}
            onCompositionEnd={() => setComposing(false)}
            onSelect={(e) =>
              setSplitAt(
                Array.from(
                  e.currentTarget.value.slice(
                    0,
                    e.currentTarget.selectionStart,
                  ),
                ).length,
              )
            }
          />
          <small>{Array.from(text).length} 字</small>
        </label>
        {textDifferences.length > 0 && (
          <section
            className="subtitle-text-comparison"
            aria-label="字幕用字对照"
          >
            <h3>字幕用字对照</h3>
            <p>字幕识读与正文有差异，请回看原片后选择。</p>
            {textDifferences.map((difference) => (
              <div className="subtitle-text-observation" key={difference.id}>
                <small>
                  {timecode(difference.start_ms)} —{" "}
                  {timecode(difference.end_ms)}
                </small>
                <p>
                  <span>正文片段</span>
                  {difference.current}
                </p>
                <p>
                  <span>
                    字幕识读 · {difference.variants[0].observations} 条记录
                  </span>
                  <b>{difference.variants[0].text}</b>
                </p>
                {difference.variants.length > 1 && (
                  <details>
                    <summary>其他识读文字</summary>
                    {difference.variants.slice(1).map((variant) => (
                      <p key={variant.evidenceIds.join(":")}>
                        {variant.text}
                        <small> · {variant.observations} 条记录</small>
                      </p>
                    ))}
                  </details>
                )}
                <div className="subtitle-text-actions">
                  <Button
                    variant="ghost"
                    onClick={() =>
                      onSeek(Math.max(0, difference.start_ms - 500))
                    }
                  >
                    回看原片
                  </Button>
                  {difference.suggestion ? (
                    <Button
                      variant="outline"
                      disabled={busy || composing}
                      onClick={() => {
                        const corrected = applyCaptionSuggestion(
                          latest.current.text,
                          difference.suggestion!,
                        );
                        if (corrected === null)
                          setError("文字已变化，请重新对照后再采用。");
                        else setText(corrected);
                      }}
                    >
                      只替换差异文字
                    </Button>
                  ) : (
                    <small>识读结果或对应位置不唯一，请手动核对。</small>
                  )}
                </div>
              </div>
            ))}
          </section>
        )}
        <label>
          角色<span className="field-hint">来自项目角色库</span>
          <select
            aria-label="说话人物"
            value={character}
            onChange={(e) => setCharacter(e.target.value)}
          >
            <option value="">未知 / 无法确认</option>
            {(roles.length ? roles : script.characters).map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        {segment.type === "dialogue" && (
          <label>
            发声方式
            <select
              aria-label="发声方式"
              value={delivery}
              onChange={(e) => setDelivery(e.target.value as Delivery)}
            >
              {deliveryOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <small>内心独白与开口对白混在一起时，请先拆分，再分别设置。</small>
          </label>
        )}
        <div className="entry-review-state">
          <span>
            {segment.verification.status === "human_verified"
              ? "人工确认"
              : segment.verification.reasons.some(
                    (r) => r.startsWith("manual") || r.startsWith("user"),
                  )
                ? "已修改 · 未确认"
                : "未校对"}
          </span>
          <small>
            {segment.timing_quality === "manual"
              ? "人工时间"
              : segment.timing_quality === "aligned"
                ? "已对应字幕"
                : "估计时间"}
          </small>
        </div>
        <details className="scene-fields">
          <summary>本集场次信息</summary>
          <label>
            昼夜 / 内外 / 地点
            <input
              aria-label="场次描述"
              value={sceneHeading}
              onChange={(e) => setSceneHeading(e.target.value)}
              onCompositionStart={() => setComposing(true)}
              onCompositionEnd={() => setComposing(false)}
            />
            <small>仅填写有依据的信息；未知内容保持待确认。</small>
          </label>
          <div className="time-fields">
            <label>
              场次开始（毫秒）
              <input
                type="number"
                value={sceneStart}
                onChange={(e) => setSceneStart(e.target.value)}
              />
            </label>
            <label>
              场次结束（毫秒）
              <input
                type="number"
                value={sceneEnd}
                onChange={(e) => setSceneEnd(e.target.value)}
              />
            </label>
          </div>
          <small>时间须覆盖本场所有条目。</small>
        </details>
        <div className="editor-primary-actions">
          <Button
            disabled={busy || !valid || composing}
            onClick={() => void save(false)}
          >
            <Save size={14} />
            {busy ? "保存中…" : "保存修改"}
          </Button>
          <Button
            variant="outline"
            disabled={busy || !valid || composing}
            onClick={() => void save(true)}
          >
            <Check size={14} />
            确认本条
          </Button>
        </div>
        <div className="editor-secondary-actions">
          <Button
            variant="outline"
            disabled={busy || !onMerge || dirty}
            onClick={onMerge}
          >
            <GitMerge size={13} />
            合并
          </Button>
          <Button
            variant="outline"
            disabled={busy || dirty || segment.type !== "dialogue"}
            onClick={() => {
              setFirstDelivery(delivery);
              setSecondDelivery(delivery);
              setShowAction(false);
              setShowSplit(!showSplit);
            }}
          >
            <Scissors size={13} />
            拆分
          </Button>
          <Button variant="outline" disabled={busy} onClick={onDelete}>
            <Trash2 size={13} />
            删除
          </Button>
        </div>
        <Button
          variant="outline"
          disabled={busy || dirty}
          onClick={() => {
            setShowSplit(false);
            setShowAction(!showAction);
          }}
        >
          <Plus size={13} />
          补充动作
        </Button>
        {showSplit && (
          <div className="split-form">
            <p>在上方文字中定位后半句起点，再填写时间分界、人物和发声方式。</p>
            <p className="split-preview-text">
              {Array.from(text).slice(0, splitAt).join("")}
              <b>｜</b>
              {Array.from(text).slice(splitAt).join("")}
            </p>
            <label>
              拆分时间（毫秒）
              <input
                type="number"
                aria-label="拆分时间（毫秒）"
                value={splitTime}
                onChange={(e) => setSplitTime(Number(e.target.value))}
              />
              <small>初始值仅为建议分界，请对照视频调整。</small>
            </label>
            <label>
              后半句说话人
              <select
                aria-label="后半句说话人"
                value={second}
                onChange={(e) => setSecond(e.target.value)}
              >
                <option value="">未知 / 无法确认</option>
                {(roles.length ? roles : script.characters).map((c) => (
                  <option value={c.id} key={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              前半句发声方式
              <select
                aria-label="前半句发声方式"
                value={firstDelivery}
                onChange={(e) => setFirstDelivery(e.target.value as Delivery)}
              >
                {deliveryOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              后半句发声方式
              <select
                aria-label="后半句发声方式"
                value={secondDelivery}
                onChange={(e) => setSecondDelivery(e.target.value as Delivery)}
              >
                {deliveryOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <Button
              disabled={
                busy ||
                dirty ||
                splitAt <= 0 ||
                splitAt >= Array.from(text).length ||
                splitTime <= segment.start_ms ||
                splitTime >= segment.end_ms
              }
              onClick={async () => {
                setBusy(true);
                setError("");
                try {
                  const before = latest.current.script;
                  const result = await api<Script>(
                    `/episodes/${script.episode_id}/segments/${segment.id}/split`,
                    {
                      method: "POST",
                      body: {
                        expected_revision: before.revision,
                        split_at: splitAt,
                        boundary_ms: splitTime,
                        second_character_id: second || null,
                        first_delivery: firstDelivery,
                        second_delivery: secondDelivery,
                      },
                    },
                  );
                  onChanged(result, before);
                  setShowSplit(false);
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              保存为两段对白
            </Button>
          </div>
        )}
        {showAction && (
          <div className="split-form">
            <p>
              对照原片补充本场可见或可听的行为，可与对白时间重叠。正文会自动添加
              △。
            </p>
            <label>
              动作内容
              <textarea
                aria-label="补充动作内容"
                value={actionText}
                rows={3}
                disabled={busy}
                placeholder="人物及具体动作，不填写推测的心理或动机"
                onChange={(e) => setActionText(e.target.value)}
              />
            </label>
            <div className="time-fields">
              <label>
                动作开始（毫秒）
                <input
                  aria-label="动作开始（毫秒）"
                  type="number"
                  disabled={busy}
                  value={actionStart}
                  onChange={(e) => setActionStart(e.target.value)}
                />
              </label>
              <label>
                动作结束（毫秒）
                <input
                  aria-label="动作结束（毫秒）"
                  type="number"
                  disabled={busy}
                  value={actionEnd}
                  onChange={(e) => setActionEnd(e.target.value)}
                />
              </label>
            </div>
            <Button
              disabled={
                busy ||
                dirty ||
                !actionText.trim() ||
                !/^\d+$/.test(actionStart) ||
                !/^\d+$/.test(actionEnd) ||
                Number(actionStart) < scene.start_ms ||
                Number(actionStart) >= Number(actionEnd) ||
                Number(actionEnd) > scene.end_ms
              }
              onClick={async () => {
                setBusy(true);
                setError("");
                try {
                  const before = latest.current.script;
                  const result = await api<Script>(
                    `/episodes/${script.episode_id}/actions`,
                    {
                      method: "POST",
                      body: {
                        expected_revision: before.revision,
                        scene_id: segment.scene_id,
                        text: actionText,
                        start_ms: Number(actionStart),
                        end_ms: Number(actionEnd),
                      },
                    },
                  );
                  onChanged(result, before);
                  setActionText("");
                  setShowAction(false);
                } catch (e) {
                  setError((e as Error).message);
                } finally {
                  setBusy(false);
                }
              }}
            >
              保存动作
            </Button>
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() => {
                setActionText("");
                setShowAction(false);
                setError("");
              }}
            >
              取消补充
            </Button>
          </div>
        )}
      </fieldset>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <details className="current-sources">
        <summary>来源与原始记录（{evidence.length}）</summary>
        <div>
          <h4>原始文字</h4>
          <p>{segment.original_text || "无原始文字记录"}</p>
        </div>
        {evidence.map((e) => (
          <div key={e.id}>
            <h4>
              {
                {
                  omni: "模型首次观察",
                  subtitle: "原片字幕",
                  user: "人工操作",
                  media_metadata: "视频信息",
                  asr: "历史语音记录",
                  vision: "历史视觉记录",
                  vad: "历史语音活动",
                }[e.kind]
              }
            </h4>
            <small>
              {timecode(e.start_ms)} — {timecode(e.end_ms)}
            </small>
            <p>{e.text || "无文字"}</p>
          </div>
        ))}
      </details>
      <Button
        variant="ghost"
        onClick={() => onSeek(Math.max(0, segment.start_ms - 2000))}
      >
        从前 2 秒回放
      </Button>
      <Button
        variant="ghost"
        disabled={busy || disabled}
        onClick={onRegenerate}
      >
        重新生成此条范围
      </Button>
    </section>
  );
}
export function Difference({ text }: { text: string; against?: string }) {
  return <>{text}</>;
}
