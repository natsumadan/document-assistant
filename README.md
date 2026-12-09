# document-assistant

Document Allocation Agentic Workflow built with **LangGraph**, **PyMuPDF**, **Gemini 2.5 Flash**, **SQLite (`clinic.db`)**, and **LangSmith (APAC)**.

## Architecture

1. **`ingest_and_ocr`** ([src/doc_alloc/ocr.py](src/doc_alloc/ocr.py)): Computes `sha256(file_bytes)` for deduplication against `clinic.db`, extracts text with PyMuPDF first, and falls back to Gemini 2.5 Flash PDF/vision OCR for scanned PDFs (with deterministic `.ocr.txt` sidecar fallback when `GEMINI_API_KEY` is unset).
2. **`extract_structured`** ([src/doc_alloc/extractor.py](src/doc_alloc/extractor.py)): Extracts `patient_tokens`, `sender`, `doc_type`, `subject`, `addressee_gp`, and `urgency_cues` using Gemini 2.5 Flash + Pydantic strict JSON (with deterministic offline fallback).
3. **`match_patient`** ([src/doc_alloc/matcher.py](src/doc_alloc/matcher.py)): Pure Python (zero LLM calls) deterministic scoring against `patients` in `clinic.db` with collision and cross-patient split detection.
4. **`urgency_guard`** ([src/doc_alloc/urgency.py](src/doc_alloc/urgency.py)): Deterministic regex/lab-threshold rules unioned with extracted urgency cues, forcing `urgent_review` even on a 100% patient ID match.
5. **`decide_route`** ([src/doc_alloc/router.py](src/doc_alloc/router.py)): Pure Python policy gate routing to `auto_file`, `needs_review`, or `urgent_review`.
6. **Persistence & Outbox**:
   - `enqueue_pms_write` -> `outbox` table (`idempotency_key = sha256(doc_hash + patient_id)`), drained by [worker.py](worker.py) via [pms_api.py](pms_api.py).
   - `write_review_queue` -> `review_queue` table with matched/conflicting signals and urgency reasons for clinic staff.
   - `audit_events` -> immutable per-stage audit trail in `clinic.db`.

## Quickstart

```bash
# Install dependencies
uv sync

# Generate the 15 synthetic pathology + specialist PDF fixtures
uv run python fixtures/generate_fixtures.py

# Run the 15-fixture evaluation suite (1 command)
uv run python eval.py

# Run unit/integration tests
uv run pytest -v

# Drain outbox manually against a persistent clinic.db
uv run python worker.py --db clinic.db
```

Copy `.env.example` to `.env` and set `GEMINI_API_KEY` (for live Gemini 2.5 Flash OCR/extraction) and `LANGSMITH_API_KEY` / `LANGSMITH_TRACING=true` (configured for `https://apac.api.smith.langchain.com`).
