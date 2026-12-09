"""Stage 2: Structured clinical document extraction (Gemini 2.5 Flash + Pydantic strict JSON)."""

from __future__ import annotations

import re

from doc_alloc.config import Settings
from doc_alloc.db import db_session, log_audit_event
from doc_alloc.models import ExtractedDocument, PatientTokens, SenderInfo
from doc_alloc.state import DocumentState

EXTRACTION_SYSTEM_PROMPT = """You are a clinical document intake parser for an Australian GP clinic.
Extract structured metadata from the clinical document text strictly matching the JSON schema.
Rules:
- Only extract identifiers explicitly present in the document; leave missing fields null.
- Normalize DOB to YYYY-MM-DD if unambiguous, otherwise keep as written.
- Extract any urgency or critical result cues verbatim into urgency_cues.
- Do not invent or guess missing patient details.
"""


def extract_with_gemini(raw_text: str, settings: Settings) -> ExtractedDocument:
    """Call Gemini 2.5 Flash with strict Pydantic JSON schema."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)
    response = client.models.generate_content(
        model=settings.gemini_model,
        contents=f"{EXTRACTION_SYSTEM_PROMPT}\n\nDOCUMENT TEXT:\n{raw_text}",
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ExtractedDocument,
            temperature=0.0,
        ),
    )
    if response.parsed is not None and isinstance(response.parsed, ExtractedDocument):
        return response.parsed
    return ExtractedDocument.model_validate_json(response.text)


def _match_field(text: str, pattern: str) -> str | None:
    m = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
    return m.group(1).strip() if m else None


def extract_deterministic_fallback(raw_text: str) -> ExtractedDocument:
    """Deterministic structured extractor used when running offline / mock mode."""
    full_name = _match_field(raw_text, r"^(?:Patient(?:\s+Name)?|Name)\s*:\s*(.+)$")
    dob = _match_field(raw_text, r"^(?:DOB|Date of Birth)\s*:\s*(.+)$")
    medicare = _match_field(raw_text, r"^(?:Medicare(?:\s+No\.?|\s+Number)?)\s*:\s*([0-9 \-]+)$")
    ihi = _match_field(raw_text, r"^(?:IHI(?:\s+Number)?)\s*:\s*([0-9 \-]+)$")
    phone = _match_field(raw_text, r"^(?:Phone|Mobile|Tel)\s*:\s*(.+)$")
    address = _match_field(raw_text, r"^(?:Address)\s*:\s*(.+)$")

    sender_org = _match_field(raw_text, r"^(?:Lab|Laboratory|Clinic|Hospital|From Org)\s*:\s*(.+)$")
    sender_name = _match_field(raw_text, r"^(?:Pathologist|Specialist|From|Signed)\s*:\s*(.+)$")
    addressee_gp = _match_field(raw_text, r"^(?:To|Attention|Attn|Copy To|GP|Addressee)\s*:\s*(.+)$")
    subject = _match_field(raw_text, r"^(?:Subject|Test|Panel|Re)\s*:\s*(.+)$") or ""
    doc_type_raw = (_match_field(raw_text, r"^(?:Document Type|Type)\s*:\s*(.+)$") or "").lower()

    lower_all = raw_text.lower()
    if "specialist" in doc_type_raw or "consultation" in doc_type_raw or "cardiology" in lower_all or "oncology" in lower_all:
        doc_type = "specialist_letter"
        sender_type = "specialist"
    elif "discharge" in doc_type_raw or "discharge summary" in lower_all:
        doc_type = "discharge_summary"
        sender_type = "hospital"
    elif "imaging" in doc_type_raw or "radiology" in lower_all or "ct " in lower_all or "mri " in lower_all:
        doc_type = "imaging"
        sender_type = "imaging"
    elif "pathology" in doc_type_raw or "laboratory" in lower_all or "haematology" in lower_all or "biochemistry" in lower_all or "lab:" in lower_all:
        doc_type = "pathology"
        sender_type = "pathology"
    else:
        doc_type = "other"
        sender_type = "unknown"

    first_name = None
    last_name = None
    if full_name:
        parts = full_name.split()
        if len(parts) >= 2:
            first_name = parts[0]
            last_name = parts[-1]

    urgency_cues: list[str] = []
    for line in raw_text.splitlines():
        l_low = line.lower()
        if any(
            kw in l_low
            for kw in (
                "urgent",
                "critical",
                "panic",
                "stat",
                "immediately",
                "malignan",
                "carcinoma",
                "suspicious",
                "elevated troponin",
                "call gp",
                "48 hours",
                "same day",
            )
        ):
            urgency_cues.append(line.strip())

    return ExtractedDocument(
        patient_tokens=PatientTokens(
            full_name=full_name,
            first_name=first_name,
            last_name=last_name,
            dob=dob,
            medicare_number=medicare.replace(" ", "").replace("-", "") if medicare else None,
            ihi_number=ihi.replace(" ", "").replace("-", "") if ihi else None,
            phone=phone,
            address=address,
        ),
        sender=SenderInfo(
            name=sender_name,
            organization=sender_org,
            sender_type=sender_type,
        ),
        doc_type=doc_type,
        subject=subject,
        addressee_gp=addressee_gp,
        urgency_cues=urgency_cues,
    )


def extract_structured_node(state: DocumentState, settings: Settings) -> dict:
    """LangGraph node 2: Extract structured clinical fields using Gemini 2.5 Flash + Pydantic."""
    raw_text = state.get("raw_text", "")
    use_mock = bool(state.get("use_mock_llm")) or not settings.gemini_api_key

    if not use_mock:
        extracted = extract_with_gemini(raw_text, settings)
        mode = "gemini_2_5_flash"
    else:
        extracted = extract_deterministic_fallback(raw_text)
        mode = "deterministic_fallback"

    db_path = state.get("db_path") or str(settings.clinic_db_path)
    with db_session(db_path) as conn:
        log_audit_event(
            conn,
            doc_hash=state["doc_hash"],
            stage="extract_structured",
            status="completed",
            detail={
                "extractor_mode": mode,
                "doc_type": extracted.doc_type,
                "subject": extracted.subject,
                "urgency_cue_count": len(extracted.urgency_cues),
            },
        )

    return {"extracted": extracted}
