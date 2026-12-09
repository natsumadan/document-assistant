"""Shared Practice Management System (PMS) API.

Designed to be shared between the Document Allocation workflow (via worker.py)
and the Clinic Voice Agent, operating against the same SQLite clinic.db.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from doc_alloc.db import db_session, log_audit_event


@dataclass(frozen=True)
class FileDocumentResult:
    """Result of an idempotent PMS document filing call."""

    pms_doc_id: str
    idempotency_key: str
    already_filed: bool


def get_patient(db_path: str | Path, patient_id: str) -> dict[str, Any] | None:
    """Fetch a single patient record from clinic.db."""
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM patients WHERE patient_id = ?",
            (patient_id,),
        ).fetchone()
        return dict(row) if row else None


def list_patient_documents(db_path: str | Path, patient_id: str) -> list[dict[str, Any]]:
    """List all PMS-filed documents for a patient."""
    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT pms_doc_id, idempotency_key, doc_hash, patient_id,
                   addressee_gp, doc_type, subject, filed_at
            FROM pms_documents
            WHERE patient_id = ?
            ORDER BY filed_at DESC
            """,
            (patient_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def file_document(
    db_path: str | Path,
    *,
    idempotency_key: str,
    doc_hash: str,
    patient_id: str,
    doc_type: str,
    subject: str,
    addressee_gp: str | None = None,
) -> FileDocumentResult:
    """Idempotently file a clinical document into the PMS.

    If `idempotency_key` already exists in `pms_documents`, returns the
    existing `pms_doc_id` with `already_filed=True` without creating a duplicate.
    """
    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT pms_doc_id FROM pms_documents WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        if existing:
            return FileDocumentResult(
                pms_doc_id=existing["pms_doc_id"],
                idempotency_key=idempotency_key,
                already_filed=True,
            )

        pms_doc_id = f"PMS-{uuid.uuid4().hex[:12].upper()}"
        conn.execute(
            """
            INSERT INTO pms_documents (
                pms_doc_id, idempotency_key, doc_hash, patient_id,
                addressee_gp, doc_type, subject
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pms_doc_id,
                idempotency_key,
                doc_hash,
                patient_id,
                addressee_gp,
                doc_type,
                subject,
            ),
        )
        log_audit_event(
            conn,
            doc_hash=doc_hash,
            stage="pms_api.file_document",
            status="filed",
            detail={
                "pms_doc_id": pms_doc_id,
                "patient_id": patient_id,
                "idempotency_key": idempotency_key,
            },
        )
        return FileDocumentResult(
            pms_doc_id=pms_doc_id,
            idempotency_key=idempotency_key,
            already_filed=False,
        )
