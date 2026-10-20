import { useEffect, useState } from "react";
type Recent = { projectId: string; episodeId: string; openedAt: number };
const key = (user: string) => `r2s:recent:${user}`;
function read(user: string): Recent[] {
  try {
    const value = JSON.parse(localStorage.getItem(key(user)) ?? "[]");
    return Array.isArray(value)
      ? value
          .filter(
            (v) =>
              typeof v.projectId === "string" &&
              typeof v.episodeId === "string" &&
              typeof v.openedAt === "number",
          )
          .slice(0, 6)
      : [];
  } catch {
    return [];
  }
}
export function rememberEpisode(
  user: string,
  projectId: string,
  episodeId: string,
) {
  try {
    const items = read(user).filter((r) => r.episodeId !== episodeId);
    localStorage.setItem(
      key(user),
      JSON.stringify(
        [{ projectId, episodeId, openedAt: Date.now() }, ...items].slice(0, 6),
      ),
    );
    window.dispatchEvent(new Event("r2s:recent"));
  } catch {
    /* Browser storage is optional. */
  }
}
export function useRecent(user: string) {
  const [items, setItems] = useState(() => read(user));
  useEffect(() => {
    const refresh = () => setItems(read(user));
    refresh();
    window.addEventListener("r2s:recent", refresh);
    window.addEventListener("storage", refresh);
    return () => {
      window.removeEventListener("r2s:recent", refresh);
      window.removeEventListener("storage", refresh);
    };
  }, [user]);
  return items;
}
