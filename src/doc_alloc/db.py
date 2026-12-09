"""Shared SQLite database schema, connection management, and synthetic patient seeding."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS patients (
    patient_id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    dob TEXT NOT NULL,
    medicare_number TEXT,
    ihi_number TEXT,
    phone TEXT,
    address TEXT,
    primary_gp TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_patients_dob ON patients(dob);
CREATE INDEX IF NOT EXISTS idx_patients_medicare ON patients(medicare_number);
CREATE INDEX IF NOT EXISTS idx_patients_ihi ON patients(ihi_number);
CREATE INDEX IF NOT EXISTS idx_patients_last_name ON patients(last_name);

CREATE TABLE IF NOT EXISTS documents (
    doc_hash TEXT PRIMARY KEY,
    source_channel TEXT NOT NULL DEFAULT 'fax',
    filename TEXT NOT NULL,
    doc_type TEXT,
    subject TEXT,
    patient_id TEXT REFERENCES patients(patient_id),
    route TEXT NOT NULL,
    ocr_mode TEXT NOT NULL,
    extracted_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    idempotency_key TEXT NOT NULL UNIQUE,
    doc_hash TEXT NOT NULL REFERENCES documents(doc_hash),
    patient_id TEXT NOT NULL REFERENCES patients(patient_id),
    addressee_gp TEXT,
    doc_type TEXT NOT NULL,
    subject TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'completed', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    processed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_outbox_status ON outbox(status);

CREATE TABLE IF NOT EXISTS review_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_hash TEXT NOT NULL UNIQUE REFERENCES documents(doc_hash),
    route TEXT NOT NULL CHECK (route IN ('needs_review', 'urgent_review')),
    candidate_patient_id TEXT REFERENCES patients(patient_id),
    matched_signals_json TEXT NOT NULL,
    conflicting_signals_json TEXT NOT NULL,
    urgency_reasons_json TEXT NOT NULL,
    extracted_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_hash TEXT NOT NULL,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_audit_doc_hash ON audit_events(doc_hash);

CREATE TABLE IF NOT EXISTS pms_documents (
    pms_doc_id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    doc_hash TEXT NOT NULL,
    patient_id TEXT NOT NULL REFERENCES patients(patient_id),
    addressee_gp TEXT,
    doc_type TEXT NOT NULL,
    subject TEXT NOT NULL,
    filed_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def get_connection(db_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection with row_factory set to sqlite3.Row."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_session(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """Context manager yielding an initialized SQLite connection."""
    conn = get_connection(db_path)
    try:
        init_db(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(conn: sqlite3.Connection) -> None:
    """Ensure all clinic.db tables and indexes exist."""
    conn.executescript(SCHEMA_SQL)


def log_audit_event(
    conn: sqlite3.Connection,
    doc_hash: str,
    stage: str,
    status: str,
    detail: dict[str, Any] | None = None,
) -> None:
    """Insert an immutable audit event into clinic.db."""
    conn.execute(
        """
        INSERT INTO audit_events (doc_hash, stage, status, detail_json)
        VALUES (?, ?, ?, ?)
        """,
        (doc_hash, stage, status, json.dumps(detail or {}, ensure_ascii=False)),
    )


DEMO_PATIENTS: list[dict[str, str]] = [
    {
        "patient_id": "PAT-1001",
        "full_name": "Eleanor Vance",
        "first_name": "Eleanor",
        "last_name": "Vance",
        "dob": "1968-04-12",
        "medicare_number": "2950123451",
        "ihi_number": "8003608833357361",
        "phone": "0412345601",
        "address": "14 Acacia Ave, Carlton VIC 3053",
        "primary_gp": "Dr. Sarah Chen",
    },
    {
        "patient_id": "PAT-1002",
        "full_name": "Liam O'Connor",
        "first_name": "Liam",
        "last_name": "O'Connor",
        "dob": "1954-11-03",
        "medicare_number": "3120456782",
        "ihi_number": "8003608833357362",
        "phone": "0412345602",
        "address": "88 Barkly St, St Kilda VIC 3182",
        "primary_gp": "Dr. Marcus Patel",
    },
    {
        "patient_id": "PAT-1003",
        "full_name": "Priya Nair",
        "first_name": "Priya",
        "last_name": "Nair",
        "dob": "1985-07-22",
        "medicare_number": "4098765431",
        "ihi_number": "8003608833357363",
        "phone": "0412345603",
        "address": "5 Rose Lane, Fitzroy VIC 3065",
        "primary_gp": "Dr. Sarah Chen",
    },
    {
        "patient_id": "PAT-1004",
        "full_name": "John Smith",
        "first_name": "John",
        "last_name": "Smith",
        "dob": "1972-02-19",
        "medicare_number": "5111222331",
        "ihi_number": "8003608833357364",
        "phone": "0412345604",
        "address": "22 High St, Kew VIC 3101",
        "primary_gp": "Dr. Marcus Patel",
    },
    {
        "patient_id": "PAT-1005",
        "full_name": "John Smith",
        "first_name": "John",
        "last_name": "Smith",
        "dob": "1979-09-30",
        "medicare_number": "5999888772",
        "ihi_number": "8003608833357365",
        "phone": "0412345605",
        "address": "91 Glenferrie Rd, Malvern VIC 3144",
        "primary_gp": "Dr. Sarah Chen",
    },
    {
        "patient_id": "PAT-1006",
        "full_name": "Mei-Ling Zhou",
        "first_name": "Mei-Ling",
        "last_name": "Zhou",
        "dob": "1949-12-08",
        "medicare_number": "6200334451",
        "ihi_number": "8003608833357366",
        "phone": "0412345606",
        "address": "3/17 Station St, Box Hill VIC 3128",
        "primary_gp": "Dr. Elena Novak",
    },
    {
        "patient_id": "PAT-1007",
        "full_name": "Arthur Pendelton",
        "first_name": "Arthur",
        "last_name": "Pendelton",
        "dob": "1941-06-15",
        "medicare_number": "7300112291",
        "ihi_number": "8003608833357367",
        "phone": "0412345607",
        "address": "40 Beach Rd, Brighton VIC 3186",
        "primary_gp": "Dr. Marcus Patel",
    },
    {
        "patient_id": "PAT-1008",
        "full_name": "Chloe Tremblay",
        "first_name": "Chloe",
        "last_name": "Tremblay",
        "dob": "1993-03-27",
        "medicare_number": "8400556671",
        "ihi_number": "8003608833357368",
        "phone": "0412345608",
        "address": "12 Lygon St, Brunswick VIC 3056",
        "primary_gp": "Dr. Elena Novak",
    },
    {
        "patient_id": "PAT-1009",
        "full_name": "David Kowalski",
        "first_name": "David",
        "last_name": "Kowalski",
        "dob": "1963-08-14",
        "medicare_number": "9500778891",
        "ihi_number": "8003608833357369",
        "phone": "0412345609",
        "address": "77 Chapel St, Windsor VIC 3181",
        "primary_gp": "Dr. Sarah Chen",
    },
    {
        "patient_id": "PAT-1010",
        "full_name": "Hannah Kowalski",
        "first_name": "Hannah",
        "last_name": "Kowalski",
        "dob": "1965-01-25",
        "medicare_number": "9500778892",
        "ihi_number": "8003608833357370",
        "phone": "0412345609",
        "address": "77 Chapel St, Windsor VIC 3181",
        "primary_gp": "Dr. Sarah Chen",
    },
]


def seed_demo_patients(conn: sqlite3.Connection) -> int:
    """Insert synthetic clinic patients idempotently. Returns count inserted."""
    inserted = 0
    for patient in DEMO_PATIENTS:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO patients (
                patient_id, full_name, first_name, last_name, dob,
                medicare_number, ihi_number, phone, address, primary_gp
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                patient["patient_id"],
                patient["full_name"],
                patient["first_name"],
                patient["last_name"],
                patient["dob"],
                patient["medicare_number"],
                patient["ihi_number"],
                patient["phone"],
                patient["address"],
                patient["primary_gp"],
            ),
        )
        inserted += cur.rowcount
    return inserted
