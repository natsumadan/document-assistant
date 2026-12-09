"""Unit and integration tests for the Document Allocation workflow."""

from __future__ import annotations

from pathlib import Path

from doc_alloc.config import get_settings
from doc_alloc.db import db_session, seed_demo_patients
from doc_alloc.graph import compute_idempotency_key, process_document
from doc_alloc.matcher import match_patients_against_db
from doc_alloc.models import PatientTokens
from doc_alloc.urgency import evaluate_urgency
import pms_api
from worker import drain_outbox_once

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


def test_patient_matcher_collision_and_disambiguation(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    with db_session(db_path) as conn:
        seed_demo_patients(conn)
        patients = [dict(r) for r in conn.execute("SELECT * FROM patients").fetchall()]

    # Ambiguous John Smith (no DOB / Medicare)
    ambig = match_patients_against_db(PatientTokens(full_name="John Smith"), patients)
    assert ambig.status == "ambiguous"
    assert ambig.collision_detected is True

    # Disambiguated John Smith (1972-02-19)
    disambig = match_patients_against_db(
        PatientTokens(full_name="John Smith", dob="1972-02-19", medicare_number="5111222331"),
        patients,
    )
    assert disambig.status == "matched"
    assert disambig.best_patient_id == "PAT-1004"
    assert disambig.collision_detected is False


def test_urgency_guard_rules_and_negations() -> None:
    urgent = evaluate_urgency("Potassium: 6.4 mmol/L\nRoutine note", "UEC", [])
    assert urgent.is_urgent is True
    assert "potassium_high" in urgent.matched_rules

    benign = evaluate_urgency("Colonoscopy normal.", "Colonoscopy", ["Non-urgent routine follow-up in 5 years"])
    assert benign.is_urgent is False


def test_end_to_end_idempotency_and_outbox(tmp_path: Path) -> None:
    db_path = tmp_path / "clinic.db"
    with db_session(db_path) as conn:
        seed_demo_patients(conn)

    settings = get_settings(db_path=db_path)
    pdf = FIXTURES_DIR / "01_path_eleanor_vance_routine.pdf"

    res1 = process_document(pdf, db_path=db_path, use_mock_llm=True, settings=settings)
    assert res1["route"] == "auto_file"
    assert res1["idempotency_key"] == compute_idempotency_key(res1["doc_hash"], "PAT-1001")

    # Drain outbox twice -> only 1 PMS document created
    drain1 = drain_outbox_once(db_path)
    assert drain1 == {"processed": 1, "failed": 0}

    # Direct idempotent call to pms_api
    dup_pms = pms_api.file_document(
        db_path,
        idempotency_key=res1["idempotency_key"],
        doc_hash=res1["doc_hash"],
        patient_id="PAT-1001",
        doc_type="pathology",
        subject="Fasting Lipid Profile & HbA1c",
    )
    assert dup_pms.already_filed is True
    assert len(pms_api.list_patient_documents(db_path, "PAT-1001")) == 1

    # Re-ingesting exact same PDF bytes -> duplicate
    res2 = process_document(pdf, db_path=db_path, use_mock_llm=True, settings=settings)
    assert res2["is_duplicate"] is True
    assert res2["route"] == "duplicate"
