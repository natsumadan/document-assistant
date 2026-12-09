"""LangGraph StateGraph assembly and Stage 6a/6b persistence nodes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from langgraph.graph import END, START, StateGraph

from doc_alloc.config import Settings, configure_langsmith, get_settings
from doc_alloc.db import db_session, log_audit_event
from doc_alloc.extractor import extract_structured_node
from doc_alloc.matcher import match_patient_node
from doc_alloc.ocr import ingest_and_ocr_node
from doc_alloc.router import decide_route_node
from doc_alloc.state import DocumentState
from doc_alloc.urgency import urgency_guard_node


def compute_idempotency_key(doc_hash: str, patient_id: str) -> str:
    """idempotency_key = sha256(doc_hash + patient_id)."""
    return hashlib.sha256(f"{doc_hash}{patient_id}".encode("utf-8")).hexdigest()


def _record_document_row(conn, state: DocumentState, patient_id: str | None) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO documents (
            doc_hash, source_channel, filename, doc_type, subject,
            patient_id, route, ocr_mode, extracted_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            state["doc_hash"],
            state.get("source_channel", "fax"),
            state.get("filename", "inbound.pdf"),
            state["extracted"].doc_type,
            state["extracted"].subject,
            patient_id,
            state["route"],
            state.get("ocr_mode", "pymupdf_text"),
            state["extracted"].model_dump_json(),
        ),
    )


def enqueue_pms_write_node(state: DocumentState, settings: Settings) -> dict:
    """LangGraph node 6a: Enqueue idempotent PMS write into clinic.db outbox."""
    db_path = state.get("db_path") or str(settings.clinic_db_path)
    doc_hash = state["doc_hash"]
    patient_id = state["match_result"].best_patient_id
    assert patient_id is not None

    extracted = state["extracted"]
    idempotency_key = compute_idempotency_key(doc_hash, patient_id)
    payload = {
        "doc_hash": doc_hash,
        "patient_id": patient_id,
        "doc_type": extracted.doc_type,
        "subject": extracted.subject or extracted.doc_type,
        "addressee_gp": extracted.addressee_gp,
        "sender": extracted.sender.model_dump(),
    }

    with db_session(db_path) as conn:
        _record_document_row(conn, state, patient_id)
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO outbox (
                idempotency_key, doc_hash, patient_id, addressee_gp,
                doc_type, subject, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                idempotency_key,
                doc_hash,
                patient_id,
                extracted.addressee_gp,
                extracted.doc_type,
                extracted.subject or extracted.doc_type,
                json.dumps(payload, ensure_ascii=False),
            ),
        )
        outbox_id = cur.lastrowid
        if not outbox_id:
            row = conn.execute(
                "SELECT id FROM outbox WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            outbox_id = row["id"] if row else None

        log_audit_event(
            conn,
            doc_hash=doc_hash,
            stage="enqueue_pms_write",
            status="enqueued",
            detail={"idempotency_key": idempotency_key, "outbox_id": outbox_id, "patient_id": patient_id},
        )

    return {"idempotency_key": idempotency_key, "outbox_id": outbox_id}


def write_review_queue_node(state: DocumentState, settings: Settings) -> dict:
    """LangGraph node 6b: Write matched/conflicting signals + urgency reasons for staff."""
    db_path = state.get("db_path") or str(settings.clinic_db_path)
    doc_hash = state["doc_hash"]
    match = state["match_result"]
    urgency = state["urgency_result"]
    candidate_id = match.best_patient_id if match.status in ("matched", "ambiguous") else None

    with db_session(db_path) as conn:
        _record_document_row(conn, state, candidate_id)
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO review_queue (
                doc_hash, route, candidate_patient_id,
                matched_signals_json, conflicting_signals_json,
                urgency_reasons_json, extracted_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_hash,
                state["route"],
                candidate_id,
                json.dumps(match.matched_signals, ensure_ascii=False),
                json.dumps(match.conflicting_signals, ensure_ascii=False),
                json.dumps(urgency.reasons, ensure_ascii=False),
                state["extracted"].model_dump_json(),
            ),
        )
        rq_id = cur.lastrowid
        if not rq_id:
            row = conn.execute(
                "SELECT id FROM review_queue WHERE doc_hash = ?",
                (doc_hash,),
            ).fetchone()
            rq_id = row["id"] if row else None

        log_audit_event(
            conn,
            doc_hash=doc_hash,
            stage="write_review_queue",
            status=state["route"],
            detail={
                "review_queue_id": rq_id,
                "candidate_patient_id": candidate_id,
                "matched_signals": match.matched_signals,
                "conflicting_signals": match.conflicting_signals,
                "urgency_reasons": urgency.reasons,
            },
        )

    return {"review_queue_id": rq_id}


def build_graph(settings: Settings | None = None):
    """Build and compile the Document Allocation LangGraph StateGraph."""
    cfg = settings or get_settings()
    configure_langsmith(cfg)

    graph = StateGraph(DocumentState)

    graph.add_node("ingest_and_ocr", lambda s: ingest_and_ocr_node(s, cfg))
    graph.add_node("extract_structured", lambda s: extract_structured_node(s, cfg))
    graph.add_node("match_patient", lambda s: match_patient_node(s, cfg))
    graph.add_node("urgency_guard", lambda s: urgency_guard_node(s, cfg))
    graph.add_node("decide_route", lambda s: decide_route_node(s, cfg))
    graph.add_node("enqueue_pms_write", lambda s: enqueue_pms_write_node(s, cfg))
    graph.add_node("write_review_queue", lambda s: write_review_queue_node(s, cfg))

    graph.add_edge(START, "ingest_and_ocr")
    graph.add_conditional_edges(
        "ingest_and_ocr",
        lambda s: "end" if s.get("is_duplicate") else "extract_structured",
        {"end": END, "extract_structured": "extract_structured"},
    )
    graph.add_edge("extract_structured", "match_patient")
    graph.add_edge("match_patient", "urgency_guard")
    graph.add_edge("urgency_guard", "decide_route")
    graph.add_conditional_edges(
        "decide_route",
        lambda s: "enqueue_pms_write" if s["route"] == "auto_file" else "write_review_queue",
        {
            "enqueue_pms_write": "enqueue_pms_write",
            "write_review_queue": "write_review_queue",
        },
    )
    graph.add_edge("enqueue_pms_write", END)
    graph.add_edge("write_review_queue", END)

    return graph.compile()


def process_document(
    file_path: str | Path,
    *,
    db_path: str | Path | None = None,
    source_channel: str = "fax",
    use_mock_llm: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Run the full document allocation workflow on a single PDF file."""
    cfg = settings or get_settings(db_path=db_path)
    compiled = build_graph(cfg)
    p = Path(file_path)
    initial_state: DocumentState = {
        "file_path": str(p),
        "filename": p.name,
        "source_channel": source_channel,
        "db_path": str(cfg.clinic_db_path),
        "use_mock_llm": use_mock_llm,
    }
    return compiled.invoke(initial_state)
