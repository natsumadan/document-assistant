"""Single-command evaluation harness for all 15 synthetic PDF fixtures."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from doc_alloc.config import get_settings
from doc_alloc.db import db_session, seed_demo_patients
from doc_alloc.graph import process_document
from worker import drain_outbox_once


def run_eval(*, use_mock: bool = False, db_path: Path | None = None) -> int:
    fixtures_dir = Path(__file__).parent / "fixtures"
    manifest_path = fixtures_dir / "manifest.json"
    if not manifest_path.exists():
        print("manifest.json not found. Run `uv run python fixtures/generate_fixtures.py` first.")
        return 1

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as tmpdir:
        eval_db = db_path or (Path(tmpdir) / "eval_clinic.db")
        if eval_db.exists():
            eval_db.unlink()

        with db_session(eval_db) as conn:
            seed_demo_patients(conn)

        settings = get_settings(db_path=eval_db)
        effective_mock = use_mock or not settings.gemini_api_key
        mode_label = "mock/offline" if effective_mock else "gemini-2.5-flash"
        print(f"Running 15-fixture evaluation (mode={mode_label}, db={eval_db})...\n")

        passed = 0
        failed = 0

        for idx, item in enumerate(manifest, start=1):
            pdf_path = fixtures_dir / item["filename"]
            result = process_document(
                pdf_path,
                db_path=eval_db,
                use_mock_llm=effective_mock,
                settings=settings,
            )

            actual_route = result["route"]
            actual_patient = result["match_result"].best_patient_id if result["match_result"].status == "matched" else None
            actual_urgent = result["urgency_result"].is_urgent

            ok = (
                actual_route == item["expected_route"]
                and actual_urgent == item["expected_urgent"]
                and (item["expected_patient_id"] is None or actual_patient == item["expected_patient_id"])
            )

            status_tag = "PASS" if ok else "FAIL"
            if ok:
                passed += 1
            else:
                failed += 1

            print(
                f"[{status_tag}] {idx:02d}. {item['filename']:<48} "
                f"route={actual_route:<13} (exp={item['expected_route']:<13}) "
                f"ocr={result.get('ocr_mode', '-')}"
            )
            if not ok:
                print(
                    f"       -> patient={actual_patient} (exp={item['expected_patient_id']}), "
                    f"urgent={actual_urgent} (exp={item['expected_urgent']}), "
                    f"match_status={result['match_result'].status}, "
                    f"conflicts={result['match_result'].conflicting_signals}"
                )

        # Verify deduplication on fixture 01
        dup_result = process_document(
            fixtures_dir / manifest[0]["filename"],
            db_path=eval_db,
            use_mock_llm=effective_mock,
            settings=settings,
        )
        dup_ok = dup_result.get("is_duplicate") is True and dup_result.get("route") == "duplicate"
        print(f"\n[{'PASS' if dup_ok else 'FAIL'}] Dedup check (re-ingesting fixture 01): route={dup_result.get('route')}")
        if not dup_ok:
            failed += 1

        # Drain outbox via worker.py -> pms_api.py
        drain_summary = drain_outbox_once(eval_db)
        expected_auto = sum(1 for m in manifest if m["expected_route"] == "auto_file")
        worker_ok = drain_summary["processed"] == expected_auto and drain_summary["failed"] == 0
        print(
            f"[{'PASS' if worker_ok else 'FAIL'}] Outbox worker drain: "
            f"processed={drain_summary['processed']} (exp={expected_auto}), failed={drain_summary['failed']}"
        )
        if not worker_ok:
            failed += 1

        with db_session(eval_db) as conn:
            audit_count = conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0]
            rq_count = conn.execute("SELECT COUNT(*) FROM review_queue").fetchone()[0]
            pms_count = conn.execute("SELECT COUNT(*) FROM pms_documents").fetchone()[0]

        print(
            f"\nSummary: {passed}/{len(manifest)} fixtures passed | "
            f"pms_documents={pms_count} | review_queue={rq_count} | audit_events={audit_count}"
        )
        return 0 if failed == 0 else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Document Allocation workflow on 15 fixtures")
    parser.add_argument("--mock", action="store_true", help="Force deterministic offline mode")
    parser.add_argument("--db", type=Path, default=None, help="Optional persistent SQLite DB path")
    args = parser.parse_args()
    sys.exit(run_eval(use_mock=args.mock, db_path=args.db))


if __name__ == "__main__":
    main()
