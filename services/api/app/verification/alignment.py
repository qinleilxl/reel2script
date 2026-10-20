"""Deterministic sequence alignment with 1:many / many:1 candidate groups.
Scores are heuristic matching features, never correctness probabilities.
"""

import re
import unicodedata

ALGORITHM_VERSION = "sequence-cer-time-1.1"


def normalize(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text), flags=re.UNICODE).lower()


def distance(a, b):
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def similarity(a, b):
    a, b = normalize(a), normalize(b)
    return 1 - distance(a, b) / max(len(a), len(b), 1)


def overlap(a, b):
    return max(0, min(a.end_ms, b.end_ms) - max(a.start_ms, b.start_ms))


def align(segments, utterances, window_ms=5000):
    left = sorted(segments, key=lambda s: (s.start_ms, s.end_ms))
    right = sorted(utterances, key=lambda s: (s.start_ms, s.end_ms))
    n, m = len(left), len(right)
    scores = [[float("-inf")] * (m + 1) for _ in range(n + 1)]
    paths = {}
    scores[0][0] = 0

    def offer(i, j, ni, nj, score, group):
        if scores[i][j] + score > scores[ni][nj]:
            scores[ni][nj] = scores[i][j] + score
            paths[ni, nj] = (i, j, group)

    for i in range(n + 1):
        for j in range(m + 1):
            if i < n:
                offer(i, j, i + 1, j, -0.6, None)
            if j < m:
                offer(i, j, i, j + 1, -0.6, None)
            for a, b in [(1, 1), *[(1, k) for k in range(2, 7)], *[(k, 1) for k in range(2, 7)]]:
                if i + a > n or j + b > m:
                    continue
                ls, rs = left[i : i + a], right[j : j + b]
                lstart, lend = min(s.start_ms for s in ls), max(s.end_ms for s in ls)
                rstart, rend = min(s.start_ms for s in rs), max(s.end_ms for s in rs)
                if max(lstart, rstart) - min(lend, rend) > window_ms:
                    continue
                # Do not merge simultaneous distinct speakers into a single sentence.
                if (a > 1 and any(overlap(x, y) > 150 for x, y in zip(ls, ls[1:]))) or (
                    b > 1 and any(overlap(x, y) > 150 for x, y in zip(rs, rs[1:]))
                ):
                    continue
                sim = similarity("".join(s.text for s in ls), "".join(s.text for s in rs))
                if (a > 1 or b > 1) and (
                    sim < 0.8
                    or any(
                        y.start_ms - x.end_ms > 750 for group in (ls, rs) for x, y in zip(group, group[1:])
                    )
                ):
                    continue
                iou = max(0, min(lend, rend) - max(lstart, rstart)) / max(
                    1, max(lend, rend) - min(lstart, rstart)
                )
                if sim < 0.35 and iou < 0.4:
                    continue
                feature = 0.78 * sim + 0.22 * iou
                offer(i, j, i + a, j + b, feature * (a + b) - 0.08 * (a + b - 2), (ls, rs, feature, sim, iou))
    matches = []
    cursor = n, m
    while cursor != (0, 0):
        i, j, group = paths[cursor]
        if group:
            matches.append(group)
        cursor = i, j
    return list(reversed(matches))
