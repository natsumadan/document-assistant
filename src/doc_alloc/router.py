"""Stage 5: Pure Python routing policy gate (auto_file | needs_review | urgent_review)."""

from __future__ import annotations

from doc_alloc.config import Settings
from doc_alloc.db import db_session, log_audit_event
from doc_alloc.models import MatchResult, RouteDecision, UrgencyResult
from doc_alloc.state import DocumentState


def decide_route(
    match_result: MatchResult,
    urgency_result: UrgencyResult,
    *,
    auto_file_min_score: float = 0.85,
) -> RouteDecision:
    """Pure Python policy gate.

    - Urgency guard overrides even a 100% patient ID match -> urgent_review.
    - High-confidence, non-conflicting single patient match -> auto_file.
    - Anything else (low score, unmatched, ambiguous, conflict) -> needs_review.
    """
    if urgency_result.is_urgent:
        return "urgent_review"

    if (
        match_result.status == "matched"
        and match_result.best_patient_id is not None
        and match_result.best_score >= auto_file_min_score
        and not match_result.collision_detected
        and not match_result.conflicting_signals
    ):
        return "auto_file"

    return "needs_review"


def decide_route_node(state: DocumentState, settings: Settings) -> dict:
    """LangGraph node 5: Apply deterministic policy gate."""
    route = decide_route(
        state["match_result"],
        state["urgency_result"],
        auto_file_min_score=settings.auto_file_min_score,
    )

    db_path = state.get("db_path") or str(settings.clinic_db_path)
    with db_session(db_path) as conn:
        log_audit_event(
            conn,
            doc_hash=state["doc_hash"],
            stage="decide_route",
            status=route,
            detail={
                "route": route,
                "match_status": state["match_result"].status,
                "best_score": state["match_result"].best_score,
                "is_urgent": state["urgency_result"].is_urgent,
            },
        )

    return {"route": route}
