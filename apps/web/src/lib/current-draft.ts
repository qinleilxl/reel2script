import { ApiError } from "./api/client";
import type { Script } from "./types";

const collections = [
  "characters",
  "scenes",
  "segments",
  "evidence",
  "review_issues",
] as const;
export type ScriptDelta = {
  kind: "script_delta";
  id: string;
  episode_id: string;
  base_revision: number;
  revision: number;
  changes: Partial<
    Pick<
      Script,
      (typeof collections)[number] | "verification_summary" | "warnings"
    >
  >;
  removed: Partial<Record<(typeof collections)[number], string[]>>;
};
export function applyScriptDelta(
  base: Script,
  result: Script | ScriptDelta,
): Script {
  if (!("kind" in result)) return result;
  if (base.id !== result.id || base.episode_id !== result.episode_id)
    throw new ApiError("EDIT_CONFLICT", "当前稿已变化，请刷新", 409);
  if (base.revision === result.revision) return base; // Lost response replay is idempotent.
  if (base.revision !== result.base_revision)
    throw new ApiError("EDIT_CONFLICT", "当前稿已被其他窗口修改，请刷新", 409);
  const next = { ...base, revision: result.revision };
  for (const name of collections) {
    const updates = result.changes[name] as { id: string }[] | undefined;
    const deleted = new Set(result.removed[name] ?? []);
    if (!updates?.length && !deleted.size) continue;
    const replacements = new Map(updates?.map((item) => [item.id, item]));
    const items = (base[name] as { id: string }[])
      .filter((item) => !deleted.has(item.id))
      .map((item) => {
        const replacement = replacements.get(item.id);
        replacements.delete(item.id);
        return replacement ?? item;
      });
    items.push(...replacements.values());
    Object.assign(next, { [name]: items });
  }
  if (result.changes.verification_summary)
    next.verification_summary = result.changes.verification_summary;
  if (result.changes.warnings) next.warnings = result.changes.warnings;
  return next;
}
