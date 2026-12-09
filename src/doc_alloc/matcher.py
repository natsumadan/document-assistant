"""Stage 3: Deterministic patient matching against clinic.db (pure Python, ZERO LLM calls)."""

from __future__ import annotations

import re
from datetime import datetime

from doc_alloc.config import Settings
from doc_alloc.db import db_session, log_audit_event
from doc_alloc.models import MatchResult, PatientCandidate, PatientTokens
from doc_alloc.state import DocumentState

_HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "prof", "sir"}


def normalize_digits(val: str | None) -> str | None:
    if not val:
        return None
    digits = re.sub(r"\D", "", val)
    return digits or None


def normalize_medicare(val: str | None) -> str | None:
    digits = normalize_digits(val)
    if not digits:
        return None
    # Strip trailing 1-digit IRN if 11 digits provided
    if len(digits) == 11:
        return digits[:10]
    return digits


def normalize_phone(val: str | None) -> str | None:
    digits = normalize_digits(val)
    if not digits:
        return None
    if digits.startswith("61") and len(digits) == 11:
        return "0" + digits[2:]
    return digits


def normalize_name(val: str | None) -> str | None:
    if not val:
        return None
    cleaned = re.sub(r"[^a-zA-Z0-9\s'-]", " ", val).lower()
    tokens = [t for t in cleaned.split() if t not in _HONORIFICS]
    return " ".join(tokens) if tokens else None


def normalize_dob(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s


def _address_tokens(val: str | None) -> set[str]:
    if not val:
        return set()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", val.lower())
    return {t for t in cleaned.split() if len(t) > 1}


def score_patient(tokens: PatientTokens, row: dict) -> PatientCandidate:
    """Score a single clinic.db patient row against extracted patient tokens."""
    score = 0.0
    matched: list[str] = []
    conflicts: list[str] = []

    ext_med = normalize_medicare(tokens.medicare_number)
    db_med = normalize_medicare(row.get("medicare_number"))
    if ext_med and db_med:
        if ext_med == db_med:
            score += 0.45
            matched.append("medicare_number")
        else:
            conflicts.append(f"medicare_mismatch({ext_med}!={db_med})")

    ext_ihi = normalize_digits(tokens.ihi_number)
    db_ihi = normalize_digits(row.get("ihi_number"))
    if ext_ihi and db_ihi:
        if ext_ihi == db_ihi:
            score += 0.45
            matched.append("ihi_number")
        else:
            conflicts.append(f"ihi_mismatch({ext_ihi}!={db_ihi})")

    ext_dob = normalize_dob(tokens.dob)
    db_dob = normalize_dob(row.get("dob"))
    if ext_dob and db_dob:
        if ext_dob == db_dob:
            score += 0.30
            matched.append("dob")
        else:
            conflicts.append(f"dob_mismatch({ext_dob}!={db_dob})")

    ext_name = normalize_name(tokens.full_name)
    if not ext_name and tokens.first_name and tokens.last_name:
        ext_name = normalize_name(f"{tokens.first_name} {tokens.last_name}")
    db_name = normalize_name(row.get("full_name"))
    if ext_name and db_name:
        if ext_name == db_name:
            score += 0.25
            matched.append("full_name")
        else:
            ext_parts = ext_name.split()
            db_parts = db_name.split()
            if ext_parts and db_parts and ext_parts[-1] == db_parts[-1]:
                if ext_parts[0][0] == db_parts[0][0]:
                    score += 0.12
                    matched.append("last_name_and_initial")
                else:
                    conflicts.append(f"first_name_mismatch({ext_name}!={db_name})")
            else:
                conflicts.append(f"name_mismatch({ext_name}!={db_name})")

    ext_phone = normalize_phone(tokens.phone)
    db_phone = normalize_phone(row.get("phone"))
    if ext_phone and db_phone:
        if ext_phone == db_phone:
            score += 0.15
            matched.append("phone")
        else:
            conflicts.append("phone_mismatch")

    ext_addr = _address_tokens(tokens.address)
    db_addr = _address_tokens(row.get("address"))
    if ext_addr and db_addr:
        overlap = len(ext_addr & db_addr) / max(len(ext_addr), 1)
        if overlap >= 0.6:
            score += 0.10
            matched.append("address")

    return PatientCandidate(
        patient_id=row["patient_id"],
        full_name=row["full_name"],
        dob=row["dob"],
        score=round(min(score, 1.0), 4),
        matched_signals=matched,
        conflicting_signals=conflicts,
    )


def match_patients_against_db(
    tokens: PatientTokens,
    patients: list[dict],
    collision_delta_threshold: float = 0.15,
) -> MatchResult:
    """Pure Python deterministic patient matcher and collision detector."""
    scored = [score_patient(tokens, p) for p in patients]
    # Keep candidates that matched at least one signal
    relevant = [c for c in scored if c.matched_signals]
    relevant.sort(key=lambda c: (c.score, len(c.matched_signals)), reverse=True)

    if not relevant:
        return MatchResult(
            status="unmatched",
            best_patient_id=None,
            best_score=0.0,
            candidates=[],
            matched_signals=[],
            conflicting_signals=["no_matching_identifiers"],
            collision_detected=False,
        )

    top = relevant[0]
    top_candidates = relevant[:5]

    # Detect cross-patient split signals (e.g. Medicare matches A, Name+DOB matches B)
    med_holders = {c.patient_id for c in relevant if "medicare_number" in c.matched_signals or "ihi_number" in c.matched_signals}
    name_dob_holders = {c.patient_id for c in relevant if "full_name" in c.matched_signals and "dob" in c.matched_signals}
    cross_patient_split = bool(med_holders and name_dob_holders and not (med_holders & name_dob_holders))

    # Detect close runner-up collision (e.g. two John Smiths without DOB/Medicare)
    close_runner_up = (
        len(relevant) >= 2
        and relevant[1].score >= 0.25
        and (top.score - relevant[1].score) < collision_delta_threshold
        and top.score < 0.85
    )

    hard_conflicts = [
        sig
        for sig in top.conflicting_signals
        if sig.startswith(("medicare_mismatch", "ihi_mismatch", "dob_mismatch", "name_mismatch", "first_name_mismatch"))
    ]

    if cross_patient_split or hard_conflicts:
        return MatchResult(
            status="conflict",
            best_patient_id=top.patient_id,
            best_score=top.score,
            candidates=top_candidates,
            matched_signals=top.matched_signals,
            conflicting_signals=hard_conflicts or ["cross_patient_identifier_split"],
            collision_detected=True,
        )

    if close_runner_up:
        return MatchResult(
            status="ambiguous",
            best_patient_id=top.patient_id,
            best_score=top.score,
            candidates=top_candidates,
            matched_signals=top.matched_signals,
            conflicting_signals=[
                f"ambiguous_candidates({top.patient_id}:{top.score}, {relevant[1].patient_id}:{relevant[1].score})"
            ],
            collision_detected=True,
        )

    return MatchResult(
        status="matched",
        best_patient_id=top.patient_id,
        best_score=top.score,
        candidates=top_candidates,
        matched_signals=top.matched_signals,
        conflicting_signals=top.conflicting_signals,
        collision_detected=False,
    )


def match_patient_node(state: DocumentState, settings: Settings) -> dict:
    """LangGraph node 3: Query clinic.db and run deterministic patient matching."""
    extracted = state["extracted"]
    db_path = state.get("db_path") or str(settings.clinic_db_path)

    with db_session(db_path) as conn:
        rows = conn.execute("SELECT * FROM patients").fetchall()
        patients = [dict(r) for r in rows]

    result = match_patients_against_db(
        extracted.patient_tokens,
        patients,
        collision_delta_threshold=settings.collision_delta_threshold,
    )

    with db_session(db_path) as conn:
        log_audit_event(
            conn,
            doc_hash=state["doc_hash"],
            stage="match_patient",
            status=result.status,
            detail={
                "best_patient_id": result.best_patient_id,
                "best_score": result.best_score,
                "collision_detected": result.collision_detected,
                "matched_signals": result.matched_signals,
                "conflicting_signals": result.conflicting_signals,
            },
        )

    return {"match_result": result}
