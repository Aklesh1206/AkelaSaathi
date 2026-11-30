"""String normalization and Levenshtein similarity (RapidFuzz-compatible 0..100 scale)."""

from __future__ import annotations

import re


def normalize_text(text: str | None) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", str(text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def levenshtein_distance(a: str, b: str) -> int:
    s1 = str(a or "")
    s2 = str(b or "")
    m, n = len(s1), len(s2)
    if m == 0:
        return n
    if n == 0:
        return m

    prev = list(range(n + 1))
    for i, ch1 in enumerate(s1, start=1):
        curr = [i]
        for j, ch2 in enumerate(s2, start=1):
            cost = 0 if ch1 == ch2 else 1
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[n]


def similarity_ratio(raw_a: str | None, raw_b: str | None) -> float:
    a = normalize_text(raw_a)
    b = normalize_text(raw_b)
    if not a and not b:
        return 100.0
    if not a or not b:
        return 0.0
    max_len = max(len(a), len(b))
    dist = levenshtein_distance(a, b)
    return round(((max_len - dist) / max_len) * 100.0, 2)
