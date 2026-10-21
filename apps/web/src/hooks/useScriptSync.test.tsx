import { describe, it, expect, vi } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { activeAt, useScriptSync } from "./useScriptSync";
const segments = [
  { id: "dialogue", start_ms: 0, end_ms: 1000 },
  { id: "action", start_ms: 500, end_ms: 2000 },
];
describe("shared half-open media clock", () => {
  it("allows overlapping highlights and clears gaps/final boundary", () => {
    expect(activeAt(segments, 0)).toEqual(["dialogue"]);
    expect(activeAt(segments, 500)).toEqual(["dialogue", "action"]);
    expect(activeAt(segments, 1000)).toEqual(["action"]);
    expect(activeAt(segments, 2000)).toEqual([]);
  });
  it("registers after ref arrives, seeks without implicit play and resets episodes", () => {
    const { result, rerender } = renderHook(
      ({ episode }) => useScriptSync(segments, episode),
      { initialProps: { episode: "one" } },
    );
    const video = document.createElement("video");
    Object.defineProperty(video, "readyState", { value: 4 });
    Object.defineProperty(video, "duration", { value: 2 });
    const play = vi.spyOn(video, "play").mockResolvedValue();
    act(() => result.current.videoRef(video));
    act(() => {
      video.currentTime = 0.6;
      video.dispatchEvent(new Event("timeupdate"));
    });
    expect(result.current.activeIds).toEqual(["dialogue", "action"]);
    act(() => result.current.seekTo(segments[0]));
    expect(video.currentTime).toBe(0);
    expect(play).not.toHaveBeenCalled();
    rerender({ episode: "two" });
    expect(result.current.activeIds).toEqual([]);
    expect(result.current.selectedId).toBe(null);
  });
});

it("does not schedule frame loops while paused and stops on pause/hidden",()=>{
 const raf=vi.spyOn(window,"requestAnimationFrame").mockReturnValue(12);
 const cancel=vi.spyOn(window,"cancelAnimationFrame").mockImplementation(()=>{});
 const {result,unmount}=renderHook(()=>useScriptSync(segments,"one"));
 const video=document.createElement("video");
 let paused=true;
 Object.defineProperty(video,"paused",{get:()=>paused});
 act(()=>result.current.videoRef(video));
 expect(raf).not.toHaveBeenCalled();
 act(()=>{paused=false;video.dispatchEvent(new Event("play"));});
 expect(raf).toHaveBeenCalledTimes(1);
 act(()=>{paused=true;video.dispatchEvent(new Event("pause"));});
 expect(cancel).toHaveBeenCalledWith(12);
 unmount();raf.mockRestore();cancel.mockRestore();
});
