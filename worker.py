"""Outbox worker: drains pending PMS writes from clinic.db via pms_api.py."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from doc_alloc.config import get_settings
from doc_alloc.db import db_session, log_audit_event
import pms_api


def drain_outbox_once(db_path: str | Path, *, limit: int = 50) -> dict[str, int]:
    """Process all currently pending outbox rows once. Returns summary counts."""
    processed = 0
    failed = 0

    with db_session(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, idempotency_key, doc_hash, patient_id, addressee_gp, doc_type, subject
            FROM outbox
            WHERE status = 'pending'
            ORDER BY id ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        pending_items = [dict(r) for r in rows]

    for item in pending_items:
        try:
            with db_session(db_path) as conn:
                conn.execute(
                    "UPDATE outbox SET status = 'processing', attempts = attempts + 1 WHERE id = ?",
                    (item["id"],),
                )

            res = pms_api.file_document(
                db_path,
                idempotency_key=item["idempotency_key"],
                doc_hash=item["doc_hash"],
                patient_id=item["patient_id"],
                doc_type=item["doc_type"],
                subject=item["subject"],
                addressee_gp=item["addressee_gp"],
            )

            with db_session(db_path) as conn:
                conn.execute(
                    """
                    UPDATE outbox
                    SET status = 'completed', processed_at = datetime('now'), last_error = NULL
                    WHERE id = ?
                    """,
                    (item["id"],),
                )
                log_audit_event(
                    conn,
                    doc_hash=item["doc_hash"],
                    stage="worker.drain_outbox",
                    status="completed",
                    detail={
                        "outbox_id": item["id"],
                        "pms_doc_id": res.pms_doc_id,
                        "already_filed": res.already_filed,
                    },
                )
            processed += 1
        except Exception as exc:
            failed += 1
            with db_session(db_path) as conn:
                conn.execute(
                    "UPDATE outbox SET status = 'failed', last_error = ? WHERE id = ?",
                    (str(exc), item["id"]),
                )
                log_audit_event(
                    conn,
                    doc_hash=item["doc_hash"],
                    stage="worker.drain_outbox",
                    status="failed",
                    detail={"outbox_id": item["id"], "error": str(exc)},
                )

    return {"processed": processed, "failed": failed}


def main() -> None:
    parser = argparse.ArgumentParser(description="Drain clinic.db outbox via pms_api.py")
    parser.add_argument("--db", default=None, help="Path to clinic.db")
    parser.add_argument("--watch", action="store_true", help="Poll continuously instead of single pass")
    parser.add_argument("--interval", type=float, default=2.0, help="Poll interval seconds in --watch mode")
    args = parser.parse_args()

    settings = get_settings(db_path=args.db)
    if not args.watch:
        summary = drain_outbox_once(settings.clinic_db_path)
        print(f"Outbox drain complete: processed={summary['processed']} failed={summary['failed']}")
        return

    print(f"Watching outbox on {settings.clinic_db_path} (interval={args.interval}s)...")
    while True:
        summary = drain_outbox_once(settings.clinic_db_path)
        if summary["processed"] or summary["failed"]:
            print(f"Drained: processed={summary['processed']} failed={summary['failed']}")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
