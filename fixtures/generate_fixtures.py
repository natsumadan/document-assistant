"""Generate 15 synthetic pathology + specialist PDF fixtures for evaluation."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont

FIXTURES_DIR = Path(__file__).parent


FIXTURE_SPECS = [
    {
        "filename": "01_path_eleanor_vance_routine.pdf",
        "expected_route": "auto_file",
        "expected_patient_id": "PAT-1001",
        "expected_urgent": False,
        "scanned": False,
        "text": """Document Type: Pathology
Lab: Melbourne Clinical Pathology
Pathologist: Dr. R. Krishnan
To: Dr. Sarah Chen
Subject: Fasting Lipid Profile & HbA1c
Patient Name: Eleanor Vance
DOB: 1968-04-12
Medicare: 2950123451
Phone: 0412345601

Results:
Total Cholesterol: 4.8 mmol/L (Ref: < 5.5)
LDL Cholesterol: 2.7 mmol/L (Ref: < 3.0)
HbA1c: 5.6% (Ref: < 6.0%)
Comment: Routine annual metabolic screen within target range.
""",
    },
    {
        "filename": "02_spec_liam_oconnor_cardio.pdf",
        "expected_route": "auto_file",
        "expected_patient_id": "PAT-1002",
        "expected_urgent": False,
        "scanned": False,
        "text": """Document Type: Specialist Letter
Clinic: Bayside Cardiology Associates
Specialist: Dr. A. Gupta
To: Dr. Marcus Patel
Subject: Routine Cardiology Follow-Up
Patient Name: Liam O'Connor
DOB: 03/11/1954
Medicare: 3120456782

Dear Dr. Patel,
Thank you for referring Liam O'Connor for routine annual review of stable hypertension.
Blood pressure today was 128/78 mmHg. Continue current antihypertensive therapy.
Routine review in 12 months.
""",
    },
    {
        "filename": "03_path_priya_nair_critical_k.pdf",
        "expected_route": "urgent_review",
        "expected_patient_id": "PAT-1003",
        "expected_urgent": True,
        "scanned": False,
        "text": """Document Type: Pathology
Lab: Victorian Diagnostics
Pathologist: Dr. M. Leung
To: Dr. Sarah Chen
Subject: UEC Biochemistry - CRITICAL RESULT
Patient Name: Priya Nair
DOB: 1985-07-22
Medicare: 4098765431

CRITICAL RESULT - CALL GP IMMEDIATELY
Potassium: 6.4 mmol/L (Ref: 3.5 - 5.2)
Creatinine: 148 umol/L (Ref: 45 - 90)
eGFR: 38 mL/min/1.73m2
""",
    },
    {
        "filename": "04_spec_meiling_zhou_malignancy.pdf",
        "expected_route": "urgent_review",
        "expected_patient_id": "PAT-1006",
        "expected_urgent": True,
        "scanned": False,
        "text": """Document Type: Specialist Letter
Clinic: Eastern Oncology & Respiratory Clinic
Specialist: Dr. H. Zhao
To: Dr. Elena Novak
Subject: CT Chest & Bronchoscopy Findings
Patient Name: Mei-Ling Zhou
DOB: 1949-12-08
Medicare: 6200334451

Dear Dr. Novak,
Bronchoscopy and CT demonstrate a 2.8 cm spiculated right upper lobe lesion suspicious for malignancy.
Please arrange urgent review within 48 hours to discuss staging PET-CT and MDT referral.
""",
    },
    {
        "filename": "05_path_john_smith_ambiguous.pdf",
        "expected_route": "needs_review",
        "expected_patient_id": None,
        "expected_urgent": False,
        "scanned": False,
        "text": """Document Type: Pathology
Lab: Metro Pathology Services
Pathologist: Dr. K. Brown
To: Dr. Marcus Patel
Subject: Vitamin D & B12 Assay
Patient Name: John Smith

Results:
25-OH Vitamin D: 68 nmol/L (Ref: > 50)
Vitamin B12: 340 pmol/L (Ref: 150 - 700)
Comment: Normal levels.
""",
    },
    {
        "filename": "06_path_john_smith_1972_disambiguated.pdf",
        "expected_route": "auto_file",
        "expected_patient_id": "PAT-1004",
        "expected_urgent": False,
        "scanned": False,
        "text": """Document Type: Pathology
Lab: Metro Pathology Services
Pathologist: Dr. K. Brown
To: Dr. Marcus Patel
Subject: Liver Function Tests
Patient Name: John Smith
DOB: 1972-02-19
Medicare: 5111222331

Results:
ALT: 24 U/L (Ref: < 40)
AST: 22 U/L (Ref: < 35)
Bilirubin: 11 umol/L (Ref: < 20)
Comment: Normal hepatic panel.
""",
    },
    {
        "filename": "07_spec_arthur_pendelton_conflict_dob.pdf",
        "expected_route": "needs_review",
        "expected_patient_id": None,
        "expected_urgent": False,
        "scanned": False,
        "text": """Document Type: Specialist Letter
Clinic: Southern Geriatrics
Specialist: Dr. P. Walsh
To: Dr. Marcus Patel
Subject: Memory Clinic Assessment
Patient Name: Arthur Pendelton
DOB: 1945-06-15
Medicare: 7300112291

Dear Dr. Patel,
I reviewed Arthur Pendelton for mild cognitive screening. MMSE 28/30.
Routine follow-up in 6 months.
""",
    },
    {
        "filename": "08_path_cross_patient_split.pdf",
        "expected_route": "needs_review",
        "expected_patient_id": None,
        "expected_urgent": False,
        "scanned": False,
        "text": """Document Type: Pathology
Lab: Melbourne Clinical Pathology
Pathologist: Dr. R. Krishnan
To: Dr. Sarah Chen
Subject: Thyroid Function Tests
Patient Name: David Kowalski
DOB: 1963-08-14
Medicare: 9500778892

Results:
TSH: 2.1 mIU/L (Ref: 0.4 - 4.0)
Free T4: 14.5 pmol/L (Ref: 10 - 20)
""",
    },
    {
        "filename": "09_spec_chloe_tremblay_routine.pdf",
        "expected_route": "auto_file",
        "expected_patient_id": "PAT-1008",
        "expected_urgent": False,
        "scanned": False,
        "text": """Document Type: Specialist Letter
Clinic: Northside Dermatology
Specialist: Dr. S. Lim
To: Dr. Elena Novak
Subject: Annual Skin Check
Patient Name: Chloe Tremblay
DOB: 1993-03-27
IHI: 8003608833357368

Dear Dr. Novak,
Full skin examination showed benign naevi only. No suspicious lesions identified.
Routine annual skin check advised.
""",
    },
    {
        "filename": "10_path_unmatched_new_patient.pdf",
        "expected_route": "needs_review",
        "expected_patient_id": None,
        "expected_urgent": False,
        "scanned": False,
        "text": """Document Type: Pathology
Lab: Victorian Diagnostics
Pathologist: Dr. M. Leung
To: Dr. Sarah Chen
Subject: Coeliac Serology
Patient Name: Julian Mercer
DOB: 1988-10-05
Medicare: 1234567890

Results:
tTG-IgA: < 2 U/mL (Negative)
""",
    },
    {
        "filename": "11_path_liam_oconnor_troponin_urgent.pdf",
        "expected_route": "urgent_review",
        "expected_patient_id": "PAT-1002",
        "expected_urgent": True,
        "scanned": False,
        "text": """Document Type: Pathology
Lab: Bayside Hospital Pathology
Pathologist: Dr. T. Nguyen
To: Dr. Marcus Patel
Subject: High-Sensitivity Troponin I
Patient Name: Liam O'Connor
DOB: 1954-11-03
Medicare: 3120456782

Results:
Troponin I: 420 ng/L (ELEVATED / CRITICAL)
Comment: Urgent clinical correlation for acute coronary syndrome recommended.
""",
    },
    {
        "filename": "12_spec_eleanor_vance_scanned_routine.pdf",
        "expected_route": "auto_file",
        "expected_patient_id": "PAT-1001",
        "expected_urgent": False,
        "scanned": True,
        "text": """Document Type: Specialist Letter
Clinic: Carlton Eye Specialists
Specialist: Dr. L. Foster
To: Dr. Sarah Chen
Subject: Diabetic Retinopathy Screen
Patient Name: Eleanor Vance
DOB: 1968-04-12
Medicare: 2950123451

Dear Dr. Chen,
Fundoscopy shows no diabetic retinopathy. Intraocular pressures normal.
Routine review in 12 months.
""",
    },
    {
        "filename": "13_path_priya_nair_scanned_inr_urgent.pdf",
        "expected_route": "urgent_review",
        "expected_patient_id": "PAT-1003",
        "expected_urgent": True,
        "scanned": True,
        "text": """Document Type: Pathology
Lab: Fitzroy Haematology
Pathologist: Dr. D. Okafor
To: Dr. Sarah Chen
Subject: Coagulation Profile - PANIC VALUE
Patient Name: Priya Nair
DOB: 1985-07-22
Medicare: 4098765431

PANIC VALUE: INR: 6.2 (Ref: 2.0 - 3.0)
Advise same-day review and withhold warfarin pending GP assessment.
""",
    },
    {
        "filename": "14_spec_david_kowalski_non_urgent_negation.pdf",
        "expected_route": "auto_file",
        "expected_patient_id": "PAT-1009",
        "expected_urgent": False,
        "scanned": False,
        "text": """Document Type: Specialist Letter
Clinic: Alfred Gastroenterology
Specialist: Dr. R. Verma
To: Dr. Sarah Chen
Subject: Surveillance Colonoscopy Report
Patient Name: David Kowalski
DOB: 1963-08-14
Medicare: 9500778891

Dear Dr. Chen,
Colonoscopy normal to caecum. No polyps or malignancy seen.
Non-urgent routine follow-up in 5 years.
""",
    },
    {
        "filename": "15_path_hannah_kowalski_routine.pdf",
        "expected_route": "auto_file",
        "expected_patient_id": "PAT-1010",
        "expected_urgent": False,
        "scanned": False,
        "text": """Document Type: Pathology
Lab: Melbourne Clinical Pathology
Pathologist: Dr. R. Krishnan
To: Dr. Sarah Chen
Subject: Full Blood Examination & Iron Studies
Patient Name: Hannah Kowalski
DOB: 1965-01-25
Medicare: 9500778892

Results:
Haemoglobin: 132 g/L (Ref: 115 - 165)
Ferritin: 74 ug/L (Ref: 30 - 300)
Comment: Normal FBE and iron stores.
""",
    },
]


def _render_text_pdf(pdf_path: Path, text: str) -> None:
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 60), text, fontsize=11, fontname="helv")
    doc.save(pdf_path)
    doc.close()


def _render_scanned_pdf(pdf_path: Path, text: str) -> None:
    """Create an image-only PDF (no text layer) + sidecar .ocr.txt for offline tests."""
    img = Image.new("RGB", (1200, 1600), color="white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()
    y = 60
    for line in text.splitlines():
        draw.text((60, y), line, fill="black", font=font)
        y += 28

    img_path = pdf_path.with_suffix(".png")
    img.save(img_path)

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, filename=str(img_path))
    doc.save(pdf_path)
    doc.close()
    img_path.unlink(missing_ok=True)

    # Sidecar for deterministic offline testing when GEMINI_API_KEY is absent
    pdf_path.with_suffix(".ocr.txt").write_text(text, encoding="utf-8")


def generate_all() -> list[dict]:
    manifest = []
    for spec in FIXTURE_SPECS:
        pdf_path = FIXTURES_DIR / spec["filename"]
        if spec["scanned"]:
            _render_scanned_pdf(pdf_path, spec["text"])
        else:
            _render_text_pdf(pdf_path, spec["text"])
        manifest.append(
            {
                "filename": spec["filename"],
                "expected_route": spec["expected_route"],
                "expected_patient_id": spec["expected_patient_id"],
                "expected_urgent": spec["expected_urgent"],
                "scanned": spec["scanned"],
            }
        )

    (FIXTURES_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    return manifest


if __name__ == "__main__":
    items = generate_all()
    print(f"Generated {len(items)} synthetic PDF fixtures in {FIXTURES_DIR}")
