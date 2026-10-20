import type { Evidence, Segment } from "./types";

// Read-only comparisons. OCR observations never change the draft or its review status.
type Character = { value: string; start: number; end: number };
type TextEdit = { start: number; end: number; text: string };
export type CaptionSuggestion = { expectedText: string; text: string };
export type CaptionDifference = {
  id: string;
  start_ms: number;
  end_ms: number;
  variants: { text: string; observations: number; evidenceIds: string[] }[];
  current: string;
  suggestion: CaptionSuggestion | null;
};

function characters(text: string): Character[] {
  const result: Character[] = [];
  let index = 0;
  for (const value of text) {
    if (/[\p{L}\p{N}]/u.test(value))
      result.push({ value, start: index, end: index + value.length });
    index += value.length;
  }
  return result;
}
const normalized = (text: string) =>
  characters(text)
    .map((c) => c.value)
    .join("");

function distance(left: string, right: string) {
  const a = Array.from(left),
    b = Array.from(right);
  let row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 0; i < a.length; i++) {
    const next = [i + 1];
    for (let j = 0; j < b.length; j++)
      next.push(
        Math.min(next[j] + 1, row[j + 1] + 1, row[j] + Number(a[i] !== b[j])),
      );
    row = next;
  }
  return row[b.length];
}

function coverage(cues: Evidence[]) {
  let total = 0,
    end = -1;
  for (const cue of [...cues].sort((a, b) => a.start_ms - b.start_ms)) {
    total += Math.max(0, cue.end_ms - Math.max(end, cue.start_ms));
    end = Math.max(end, cue.end_ms);
  }
  return total;
}

/** Match a caption inside a speaking turn, editing letters only and retaining punctuation.
 * Multiple plausible locations or edit paths produce an observation without a replacement.
 */
function align(text: string, caption: string) {
  const target = characters(text),
    query = characters(caption);
  const n = query.length,
    m = target.length;
  if (n < 5 || n > 160 || m > 2000 || m < n - 2) return null;
  const limit = Math.min(2, Math.floor(n * 0.2));
  const width = m + 1;
  const cells = new Uint16Array((n + 1) * width);
  for (let i = 1; i <= n; i++) {
    cells[i * width] = i;
    for (let j = 1; j <= m; j++)
      cells[i * width + j] = Math.min(
        cells[(i - 1) * width + j] + 1,
        cells[i * width + j - 1] + 1,
        cells[(i - 1) * width + j - 1] +
          Number(query[i - 1].value !== target[j - 1].value),
      );
  }
  const best = Math.min(...cells.subarray(n * width));
  if (best === 0) return { identical: true as const };
  if (best > limit) return null;
  const found: { text: string; span: string; boundary: number }[] = [];
  let visited = 0,
    incomplete = false;
  for (let finish = 1; finish <= m; finish++) {
    if (cells[n * width + finish] !== best) continue;
    const stack = [{ i: n, j: finish, edits: [] as TextEdit[], matches: 0 }];
    while (stack.length) {
      if (++visited > 512) {
        incomplete = true;
        break;
      }
      const { i, j, edits, matches } = stack.pop()!;
      if (i === 0) {
        if (matches < 4 || j === finish) continue;
        const start = target[j].start,
          end = target[finish - 1].end;
        const span = text.slice(start, end);
        if (/[。！？!?；;\n]/u.test(span)) continue;
        let result = text;
        // Backtracking emits edits from right to left, including repeated insertions.
        for (const edit of edits)
          result =
            result.slice(0, edit.start) + edit.text + result.slice(edit.end);
        const startBoundary = j === 0 || target[j - 1].end < start;
        const endBoundary = finish === m || end < target[finish].start;
        found.push({
          text: result,
          span,
          boundary: Number(startBoundary) * 2 + Number(endBoundary),
        });
        continue;
      }
      const cost = cells[i * width + j];
      if (j > 0) {
        const change = query[i - 1].value !== target[j - 1].value;
        if (cost === cells[(i - 1) * width + j - 1] + Number(change))
          stack.push({
            i: i - 1,
            j: j - 1,
            matches: matches + Number(!change),
            edits: change
              ? [
                  ...edits,
                  {
                    start: target[j - 1].start,
                    end: target[j - 1].end,
                    text: query[i - 1].value,
                  },
                ]
              : edits,
          });
        if (cost === cells[i * width + j - 1] + 1)
          stack.push({
            i,
            j: j - 1,
            matches,
            edits: [
              ...edits,
              { start: target[j - 1].start, end: target[j - 1].end, text: "" },
            ],
          });
      }
      if (cost === cells[(i - 1) * width + j] + 1) {
        const position =
          j === finish
            ? (target[j - 1]?.end ?? 0)
            : (target[j]?.start ?? text.length);
        stack.push({
          i: i - 1,
          j,
          matches,
          edits: [
            ...edits,
            { start: position, end: position, text: query[i - 1].value },
          ],
        });
      }
    }
    if (incomplete) break;
  }
  if (!found.length) return null;
  const boundary = Math.max(...found.map((item) => item.boundary));
  const choices = found.filter((item) => item.boundary === boundary);
  const unique = new Set(choices.map((item) => item.text));
  return {
    identical: false as const,
    current: choices[0].span,
    suggestion:
      !incomplete && unique.size === 1
        ? { expectedText: text, text: choices[0].text }
        : null,
  };
}

export function subtitleTextDifferences(
  segment: Pick<Segment, "type" | "text">,
  evidence: Evidence[],
): CaptionDifference[] {
  if (segment.type !== "dialogue") return [];
  const cues = evidence
    .filter(
      (e) =>
        e.kind === "subtitle" &&
        e.metadata.source === "burned_in_ocr" &&
        e.metadata.subtitle_kind === "dialogue_subtitle" &&
        e.end_ms > e.start_ms &&
        normalized(e.text).length >= 5,
    )
    .sort((a, b) => a.start_ms - b.start_ms || a.end_ms - b.end_ms);
  const groups: Evidence[][] = [];
  for (const cue of cues) {
    const previous = groups.at(-1);
    const first = previous?.[0];
    const left = first ? normalized(first.text) : "",
      right = normalized(cue.text);
    if (
      previous &&
      first &&
      cue.start_ms <= Math.max(...previous.map((e) => e.end_ms)) + 500 &&
      Math.abs(left.length - right.length) <= 2 &&
      distance(left, right) <= Math.min(2, Math.floor(right.length * 0.2))
    )
      previous.push(cue);
    else groups.push([cue]);
  }
  const result: CaptionDifference[] = [];
  for (const group of groups) {
    const variants = new Map<string, Evidence[]>();
    for (const cue of group) {
      const key = normalized(cue.text);
      variants.set(key, [...(variants.get(key) ?? []), cue]);
    }
    const ordered = [...variants.values()].sort(
      (a, b) => coverage(b) - coverage(a),
    );
    const leading = ordered.filter(
      (items) => coverage(items) === coverage(ordered[0]),
    );
    const matches = leading.map((items) => align(segment.text, items[0].text));
    // A tied observation matching the draft does not justify a mismatch warning.
    if (matches.some((match) => match?.identical)) continue;
    const aligned = matches.find((match) => match && !match.identical);
    if (!aligned || aligned.identical) continue;
    result.push({
      id: group[0].id,
      start_ms: Math.min(...group.map((cue) => cue.start_ms)),
      end_ms: Math.max(...group.map((cue) => cue.end_ms)),
      variants: ordered.map((items) => ({
        text: items[0].text,
        observations: items.length,
        evidenceIds: items.map((item) => item.id),
      })),
      current: aligned.current,
      suggestion: leading.length === 1 ? aligned.suggestion : null,
    });
  }
  return result;
}

export function applyCaptionSuggestion(
  current: string,
  suggestion: CaptionSuggestion,
) {
  return current === suggestion.expectedText ? suggestion.text : null;
}
