export type Interval = { id: string; start_ms: number; end_ms: number };
/** Sorted starts + prefix maximum ends preserve overlaps and bound backwards scans. */
export function intervalIndex(segments: Interval[]) {
  const rows = segments
    .map((item, order) => ({ ...item, order }))
    .sort((a, b) => a.start_ms - b.start_ms || a.order - b.order);
  const maxEnd: number[] = [];
  rows.forEach((row, i) => {
    maxEnd[i] = Math.max(row.end_ms, maxEnd[i - 1] ?? -Infinity);
  });
  return (ms: number): string[] => {
    let low = 0,
      high = rows.length;
    while (low < high) {
      const mid = (low + high) >>> 1;
      if (rows[mid].start_ms <= ms) low = mid + 1;
      else high = mid;
    }
    const active: typeof rows = [];
    for (let i = low - 1; i >= 0 && maxEnd[i] > ms; i--)
      if (rows[i].end_ms > ms) active.push(rows[i]);
    return active.sort((a, b) => a.order - b.order).map((row) => row.id);
  };
}
