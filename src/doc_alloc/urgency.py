"""Stage 4: Deterministic urgency_guard (regex/rules + extracted cue union)."""

from __future__ import annotations

import re

from doc_alloc.config import Settings
from doc_alloc.db import db_session, log_audit_event
from doc_alloc.models import UrgencyResult
from doc_alloc.state import DocumentState

# Deterministic clinical & administrative urgency rules
URGENCY_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("critical_flag", re.compile(r"\b(?:critical|panic\s+value|critical\s+result|stat|call\s+gp\s+immediately)\b", re.I)),
    ("potassium_high", re.compile(r"\b(?:potassium|k\+?)\s*[:=]?\s*(?:[6-9]\.\d|\d{2,}\.\d)\b", re.I)),
    ("potassium_low", re.compile(r"\b(?:potassium|k\+?)\s*[:=]?\s*(?:1\.\d|2\.[0-7])\b", re.I)),
    ("troponin_elevated", re.compile(r"\btroponin\b.{0,40}\b(?:elevated|high|positive|critical|>\s*\d+)\b", re.I)),
    ("haemoglobin_critical", re.compile(r"\b(?:haemoglobin|hemoglobin|hb)\s*[:=]?\s*(?:[1-6]\d)\s*(?:g/l)?\b", re.I)),
    ("inr_critical", re.compile(r"\binr\s*[:=]?\s*(?:[5-9]\.\d|\d{2,}\.\d)\b", re.I)),
    ("malignancy_cue", re.compile(r"\b(?:malignan\w*|carcinoma|adenocarcinoma|suspicious\s+for\s+malignancy|biopsy\s+positive)\b", re.I)),
    ("acute_cardiopulm", re.compile(r"\b(?:acute\s+coronary|pulmonary\s+embolism|nstemi|stemi|aortic\s+dissection|sepsis)\b", re.I)),
    ("urgent_specialist_timeframe", re.compile(r"\b(?:urgent\s+review|same[- ]day\s+review|within\s+(?:24|48)\s+hours|immediate\s+follow[- ]?up|urgent\s+referral)\b", re.I)),
]

_BENIGN_NEGATIONS = re.compile(
    r"\b(?:non[- ]?urgent|not\s+urgent|no\s+urgent|routine\s+follow[- ]?up|normal\s+limits|no\s+critical|no\s+suspicious|no\s+(?:[\w\s,]{0,20}\s+)?malignancy|negative\s+for\s+malignancy|no\s+evidence\s+of\s+malignancy)\b",
    re.I,
)


def _is_negated_in_line(haystack: str, match_start: int) -> bool:
    """Return True if the regex match is negated earlier in the same sentence/line."""
    line_start = haystack.rfind("\n", 0, match_start) + 1
    line_end = haystack.find("\n", match_start)
    if line_end == -1:
        line_end = len(haystack)
    line = haystack[line_start:line_end]
    return bool(_BENIGN_NEGATIONS.search(line))


def evaluate_urgency(raw_text: str, subject: str, extracted_cues: list[str]) -> UrgencyResult:
    """Combine deterministic regex/lab rules with LLM-extracted urgency cues."""
    haystack = f"{subject}\n{raw_text}"
    matched_rules: list[str] = []
    reasons: list[str] = []

    for rule_name, pattern in URGENCY_RULES:
        for m in pattern.finditer(haystack):
            if _is_negated_in_line(haystack, m.start()):
                continue
            matched_rules.append(rule_name)
            reasons.append(f"rule:{rule_name} ({m.group(0).strip()})")
            break

    filtered_cues: list[str] = []
    for cue in extracted_cues:
        cleaned = cue.strip()
        if not cleaned:
            continue
        if _BENIGN_NEGATIONS.search(cleaned):
            continue
        filtered_cues.append(cleaned)
        if not any(cleaned.lower() in r.lower() for r in reasons):
            reasons.append(f"cue:{cleaned}")

    is_urgent = bool(matched_rules or filtered_cues)
    return UrgencyResult(
        is_urgent=is_urgent,
        reasons=reasons,
        matched_rules=matched_rules,
        combined_cues=filtered_cues,
    )


def urgency_guard_node(state: DocumentState, settings: Settings) -> dict:
    """LangGraph node 4: Force urgent_review if critical lab or specialist cues detected."""
    extracted = state["extracted"]
    result = evaluate_urgency(
        raw_text=state.get("raw_text", ""),
        subject=extracted.subject,
        extracted_cues=extracted.urgency_cues,
    )

    db_path = state.get("db_path") or str(settings.clinic_db_path)
    with db_session(db_path) as conn:
        log_audit_event(
            conn,
            doc_hash=state["doc_hash"],
            stage="urgency_guard",
            status="urgent" if result.is_urgent else "routine",
            detail={
                "is_urgent": result.is_urgent,
                "matched_rules": result.matched_rules,
                "reasons": result.reasons,
            },
        )

    return {"urgency_result": result}
