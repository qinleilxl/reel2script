import type { components } from "./api/schema";
export type Project = components["schemas"]["ProjectOutput"];
export function durationLabel(ms: number | null | undefined) {
  if (!ms) return "—";
  return `${String(Math.floor(ms / 60000)).padStart(2, "0")}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;
}
