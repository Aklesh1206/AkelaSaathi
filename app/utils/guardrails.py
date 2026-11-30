"""Hard safety & privacy guardrails (G1-G12 from pipeline.md Section 3)."""

from __future__ import annotations

import re

GUARDRAILS_CATALOG = [
    {"id": "G1", "title": "Non-clinical phrasing", "rule": 'Never output clinical labels ("depressed", "lonely", "dementia") or diagnoses.'},
    {"id": "G2", "title": "Deterministic medicine verification", "rule": "Strip OCR + regex + exact strength match; no LLM guesses what a tablet is."},
    {"id": "G3", "title": "Fixed medicine reminders", "rule": "Bandit scheduler only moves social check-ins; medicine times stay fixed."},
    {"id": "G4", "title": "Human fallback everywhere", "rule": "Unreadable / mismatch / low confidence always offers to call family."},
    {"id": "G5", "title": "Events-only digest", "rule": "Family digest consumes structured events only, never raw audio or transcripts."},
    {"id": "G6", "title": "Parent controls sharing", "rule": '"Ye mat batana" holds items back; withdrawing consent stops digest.'},
    {"id": "G7", "title": "Never claim 112 was called", "rule": "Escalation instructs parent to dial 112 and alerts family."},
    {"id": "G8", "title": "Confirmation before alarm", "rule": 'One-word "haan/na" check precedes escalation after keyword hit.'},
    {"id": "G9", "title": "Per-parent isolation", "rule": "Baselines and bandit state are stored per parent, never pooled."},
    {"id": "G10", "title": "Warm, short Hinglish", "rule": '1-2 short respectful ("aap") sentences; no medical jargon or shaming.'},
    {"id": "G11", "title": "Ambiguity blocks auto-resolve", "rule": "Two close drug matches within 5 points never auto-resolve; ask family."},
    {"id": "G12", "title": "Expired strip always announced", "rule": "Expired medicine date is always spoken aloud regardless of match."},
]

_CLINICAL_BANNED_PATTERNS = [
    re.compile(r"\bdepress(ed|ion|ing)?\b", re.IGNORECASE),
    re.compile(r"\blonely\b", re.IGNORECASE),
    re.compile(r"\bloneliness\b", re.IGNORECASE),
    re.compile(r"\bdementia\b", re.IGNORECASE),
    re.compile(r"\balzheimer'?s?\b", re.IGNORECASE),
    re.compile(r"\bdiagnos(is|e|ed)\b", re.IGNORECASE),
    re.compile(r"\bpsychiatric\b", re.IGNORECASE),
    re.compile(r"\bclinical\b", re.IGNORECASE),
    re.compile(r"\bmental\s+illness\b", re.IGNORECASE),
]

_EMERGENCY_FALSE_CLAIMS = [
    re.compile(r"\bwe\s+(have\s+)?called\s+(an\s+)?ambulance\b", re.IGNORECASE),
    re.compile(r"\bemergency\s+services\s+(are|were)\s+(called|dispatched|on\s+the\s+way)\b", re.IGNORECASE),
    re.compile(r"\b112\s+(has\s+been|was)\s+called\b", re.IGNORECASE),
]


def enforce_non_clinical_output(text: str | None) -> tuple[str, bool]:
    clean = str(text or "")
    redacted = False

    for pattern in _CLINICAL_BANNED_PATTERNS:
        if pattern.search(clean):
            redacted = True
            clean = pattern.sub("thoda shaant", clean)

    for pattern in _EMERGENCY_FALSE_CLAIMS:
        if pattern.search(clean):
            redacted = True
            clean = pattern.sub("kripya 112 par phone kijiye", clean)

    return clean, redacted


def apply_digest_privacy_filter(lines: list[str], held_back_refs: list[str]) -> tuple[list[str], list[dict]]:
    normalized_holds = [str(s or "").lower() for s in held_back_refs if s]
    kept: list[str] = []
    removed: list[dict] = []

    for line in lines:
        lower = line.lower()
        hits_hold = any(
            any(tok in lower for tok in ref.split() if len(tok) > 3)
            for ref in normalized_holds
        )
        hits_clinical = any(p.search(line) for p in _CLINICAL_BANNED_PATTERNS)

        if hits_hold or hits_clinical:
            removed.append({"line": line, "reason": "parent_hold_back" if hits_hold else "non_clinical_guardrail"})
        else:
            sanitized, _ = enforce_non_clinical_output(line)
            kept.append(sanitized)

    return kept, removed
