"""LangGraph StateGraph state definition."""

from __future__ import annotations

from typing import Any, TypedDict

from doc_alloc.models import (
    ExtractedDocument,
    MatchResult,
    RouteDecision,
    UrgencyResult,
)


class DocumentState(TypedDict, total=False):
    """Shared state passed across all LangGraph nodes."""

    # Inputs
    file_path: str
    filename: str
    source_channel: str
    file_bytes: bytes
    db_path: str
    use_mock_llm: bool

    # Stage 1: ingest_and_ocr
    doc_hash: str
    is_duplicate: bool
    duplicate_existing_route: str | None
    ocr_mode: str  # "pymupdf_text" | "gemini_vision" | "mock_vision"
    raw_text: str
    page_count: int

    # Stage 2: extract_structured
    extracted: ExtractedDocument

    # Stage 3: match_patient
    match_result: MatchResult

    # Stage 4: urgency_guard
    urgency_result: UrgencyResult

    # Stage 5: decide_route
    route: RouteDecision

    # Stage 6a / 6b outputs
    idempotency_key: str | None
    outbox_id: int | None
    review_queue_id: int | None
    error: str | None
    metadata: dict[str, Any]
