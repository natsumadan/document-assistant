"""Stage 1: Document ingestion, SHA-256 deduplication, PyMuPDF text extraction, and Gemini Vision OCR fallback."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf as fitz

from doc_alloc.config import Settings
from doc_alloc.db import db_session, log_audit_event
from doc_alloc.state import DocumentState


def compute_sha256(data: bytes) -> str:
    """Compute hex SHA-256 digest of raw file bytes."""
    return hashlib.sha256(data).hexdigest()


def extract_text_pymupdf(file_bytes: bytes) -> tuple[str, int]:
    """Extract embedded text layer from PDF bytes using PyMuPDF."""
    doc = fitz.open(stream=file_bytes, filetype="pdf")
    try:
        pages = [page.get_text("text") or "" for page in doc]
        return "\n".join(pages).strip(), len(doc)
    finally:
        doc.close()


def ocr_with_gemini_vision(file_bytes: bytes, settings: Settings) -> str:
    """Fallback OCR for scanned PDFs using Gemini 2.5 Flash PDF/vision."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=[
            types.Part.from_bytes(data=file_bytes, mime_type="application/pdf"),
            (
                "Transcribe all text from this scanned clinical document verbatim. "
                "Preserve patient identifiers, lab values, units, flags, sender, "
                "addressee GP, and any urgency notices."
            ),
        ],
    )
    return (response.text or "").strip()


def ocr_scanned_fallback_offline(file_bytes: bytes, file_path: str | None = None) -> str:
    """Offline fallback for scanned PDFs when no Gemini API key is configured.

    Checks if a sidecar `.ocr.txt` or PDF metadata `subject`/`keywords` carries
    a synthetic scan transcription for deterministic offline testing.
    """
    if file_path:
        sidecar = Path(file_path).with_suffix(".ocr.txt")
        if sidecar.exists():
            return sidecar.read_text(encoding="utf-8").strip()

    doc = fitz.open(stream=file_bytes, filetype="pdf")
    try:
        meta = doc.metadata or {}
        if meta.get("keywords"):
            return meta["keywords"].strip()
    finally:
        doc.close()
    return ""


def ingest_and_ocr_node(state: DocumentState, settings: Settings) -> dict:
    """LangGraph node 1: dedup via sha256(file_bytes), PyMuPDF text first, Gemini Vision fallback."""
    file_bytes = state.get("file_bytes")
    file_path = state.get("file_path", "")
    if file_bytes is None:
        file_bytes = Path(file_path).read_bytes()

    filename = state.get("filename") or (Path(file_path).name if file_path else "inbound.pdf")
    doc_hash = compute_sha256(file_bytes)
    db_path = state.get("db_path") or str(settings.clinic_db_path)

    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT route FROM documents WHERE doc_hash = ?",
            (doc_hash,),
        ).fetchone()
        if existing:
            log_audit_event(
                conn,
                doc_hash=doc_hash,
                stage="ingest_and_ocr",
                status="duplicate_skipped",
                detail={"filename": filename, "existing_route": existing["route"]},
            )
            return {
                "file_bytes": file_bytes,
                "filename": filename,
                "doc_hash": doc_hash,
                "is_duplicate": True,
                "duplicate_existing_route": existing["route"],
                "route": "duplicate",
            }

    text, page_count = extract_text_pymupdf(file_bytes)
    if len(text) >= settings.ocr_min_chars:
        ocr_mode = "pymupdf_text"
    else:
        use_mock = bool(state.get("use_mock_llm")) or not settings.gemini_api_key
        if not use_mock:
            text = ocr_with_gemini_vision(file_bytes, settings)
            ocr_mode = "gemini_vision"
        else:
            text = ocr_scanned_fallback_offline(file_bytes, file_path)
            ocr_mode = "mock_vision"

    with db_session(db_path) as conn:
        log_audit_event(
            conn,
            doc_hash=doc_hash,
            stage="ingest_and_ocr",
            status="completed",
            detail={
                "filename": filename,
                "ocr_mode": ocr_mode,
                "char_count": len(text),
                "page_count": page_count,
            },
        )

    return {
        "file_bytes": file_bytes,
        "filename": filename,
        "doc_hash": doc_hash,
        "is_duplicate": False,
        "ocr_mode": ocr_mode,
        "raw_text": text,
        "page_count": page_count,
    }
