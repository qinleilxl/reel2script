import { intervalIndex } from "../lib/interval-index";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
export type Timed = {
  id: string;
  start_ms: number;
  end_ms: number;
  type?: string;
};
export const activeAt = (segments: Timed[], ms: number) =>
  segments.filter((s) => s.start_ms <= ms && ms < s.end_ms).map((s) => s.id);
export function useScriptSync(segments: Timed[], episodeId: string) {
  const [video, setVideo] = useState<HTMLVideoElement | null>(null);
  const [activeIds, setActiveIds] = useState<string[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const loopRef = useRef<{ start_ms: number; end_ms: number } | null>(null);
  const activeAtTime = useMemo(() => intervalIndex(segments), [segments]);
  const sync = useCallback(() => {
    if (!video) return;
    let ms = Math.round(video.currentTime * 1000);
    if (loopRef.current && ms >= loopRef.current.end_ms) {
      video.currentTime = loopRef.current.start_ms / 1000;
      ms = loopRef.current.start_ms;
    }
    const next = activeAtTime(ms);
    setActiveIds((previous) =>
      previous.length === next.length && previous.every((v, i) => v === next[i])
        ? previous
        : next,
    );
  }, [video, activeAtTime]);
  useEffect(() => {
    setActiveIds([]);
    setSelectedId(null);
    loopRef.current = null;
    setError("");
  }, [episodeId]);
  useEffect(() => {
    if (!video) return;
    const events = [
      "timeupdate",
      "seeked",
      "seeking",
      "loadedmetadata",
      "pause",
      "play",
      "ratechange",
      "ended",
    ];
    let frame = 0;
    const stop = () => { cancelAnimationFrame(frame); frame = 0; };
    const update = () => {
      frame = 0;
      sync();
      if (!video.paused && !video.ended && !document.hidden) frame = requestAnimationFrame(update);
    };
    const refresh = () => {
      sync();
      if (video.paused || video.ended || document.hidden) stop();
      else if (!frame) frame = requestAnimationFrame(update);
    };
    events.forEach((event) => video.addEventListener(event, refresh));
    document.addEventListener("visibilitychange", refresh);
    refresh();
    return () => {
      events.forEach((event) => video.removeEventListener(event, refresh));
      document.removeEventListener("visibilitychange", refresh);
      stop();
    };
  }, [video, sync]);
  const seekTo = useCallback(
    (segment: Timed, autoplay = false) => {
      setSelectedId(segment.id);
      setError("");
      if (!video || video.readyState < 1) {
        setError("视频尚未就绪，请等待媒体加载");
        return;
      }
      const target = segment.start_ms / 1000;
      if (!Number.isFinite(video.duration) || target > video.duration) {
        setError("定位时间超出视频范围");
        return;
      }
      if (
        video.seekable.length &&
        !Array.from({ length: video.seekable.length }, (_, i) => i).some(
          (i) =>
            video.seekable.start(i) <= target &&
            target <= video.seekable.end(i),
        )
      ) {
        setError("该区间尚不可定位，请等待视频加载");
        return;
      }
      video.currentTime = target;
      sync();
      if (autoplay)
        void video
          .play()
          .catch(() => setError("浏览器阻止播放，请点击视频播放按钮"));
    },
    [video, sync],
  );
  const setLoop = (range: { start_ms: number; end_ms: number } | null) => {
    loopRef.current = range;
  };
  return {
    videoRef: setVideo,
    video,
    activeIds,
    selectedId,
    seekTo,
    setLoop,
    error,
    sync,
  };
}
