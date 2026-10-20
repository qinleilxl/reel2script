import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api/client";
export type PreviewSegment = {
  id?: string;
  scene_id?: string;
  type?: string;
  character_id?: string | null;
  delivery?: string;
  text?: string;
  start_ms?: number;
  end_ms?: number;
};
export type GenerationSnapshot = {
  job_id: string;
  state: string;
  stage: string | null;
  terminal: boolean;
  revision: number;
  result_current_script_id?: string | null;
  result_revision?: number | null;
  error?: { code: string; message: string } | null;
  preview: null | {
    phase: string;
    characters: { id?: string; name?: string }[];
    scenes: {
      id?: string;
      heading?: string;
      display_heading?: string;
      index?: number;
    }[];
    segments: PreviewSegment[];
    timing_ready_ids: string[];
    processed_ms?: number;
    duration_ms?: number;
    context_episode_numbers?: number[];
  };
};

export function useGenerationPreview(
  jobId: string | undefined,
  running: boolean,
  onTerminal: () => void,
) {
  const [snapshot, setSnapshot] = useState<GenerationSnapshot | null>(null);
  const [connection, setConnection] = useState<
    "connecting" | "live" | "reconnecting" | "closed"
  >("connecting");
  const callback = useRef(onTerminal);
  callback.current = onTerminal;
  useEffect(() => {
    setSnapshot(null);
    if (!jobId) {
      setConnection("closed");
      return;
    }
    setConnection("connecting");
    let stopped = false,
      finished = false;
    let timer: number | undefined;
    let source: EventSource | undefined;
    const receive = (data: GenerationSnapshot) => {
      if (stopped || data.job_id !== jobId) return;
      setSnapshot(data);
      setConnection("live");
      if (data.terminal && !finished) {
        finished = true;
        source?.close();
        setConnection("closed");
        callback.current();
      }
    };
    const poll = async () => {
      try {
        receive(await api<GenerationSnapshot>(`/jobs/${jobId}/preview`));
      } catch {
        if (!stopped) setConnection("reconnecting");
      }
      if (!stopped && !finished)
        timer = window.setTimeout(() => void poll(), 1500);
    };
    if (typeof EventSource === "undefined") void poll();
    else {
      source = new EventSource(`/api/v1/jobs/${jobId}/events`, {
        withCredentials: true,
      });
      source.addEventListener("preview", (event) => {
        try {
          receive(JSON.parse((event as MessageEvent).data));
        } catch {
          setConnection("reconnecting");
        }
      });
      source.addEventListener("unavailable", () => {
        source?.close();
        setConnection("closed");
      });
      source.onerror = () => {
        if (!stopped && !finished) setConnection("reconnecting");
      };
    }
    return () => {
      stopped = true;
      source?.close();
      if (timer) window.clearTimeout(timer);
    };
  }, [jobId, running]);
  return { snapshot: snapshot?.job_id === jobId ? snapshot : null, connection };
}
