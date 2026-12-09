"""Pydantic schemas for structured extraction, patient matching, and routing."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class PatientTokens(BaseModel):
    """Identifying tokens extracted from an inbound clinical document."""

    full_name: str | None = Field(default=None, description="Patient full name")
    first_name: str | None = Field(default=None, description="Patient given name")
    last_name: str | None = Field(default=None, description="Patient family name")
    dob: str | None = Field(default=None, description="Date of birth (YYYY-MM-DD or raw)")
    medicare_number: str | None = Field(default=None, description="10-digit Medicare number")
    ihi_number: str | None = Field(default=None, description="16-digit Individual Healthcare Identifier")
    phone: str | None = Field(default=None, description="Patient phone number")
    address: str | None = Field(default=None, description="Patient residential address")


class SenderInfo(BaseModel):
    """Originating lab, specialist, or clinic."""

    name: str | None = Field(default=None, description="Clinician or pathologist name")
    organization: str | None = Field(default=None, description="Lab, hospital, or specialist clinic")
    sender_type: Literal["pathology", "specialist", "imaging", "hospital", "unknown"] = "unknown"


class ExtractedDocument(BaseModel):
    """Strict JSON schema for Gemini 2.5 Flash structured extraction."""

    patient_tokens: PatientTokens = Field(default_factory=PatientTokens)
    sender: SenderInfo = Field(default_factory=SenderInfo)
    doc_type: Literal[
        "pathology",
        "specialist_letter",
        "imaging",
        "discharge_summary",
        "other",
    ] = "other"
    subject: str = Field(default="", description="Concise clinical subject or test panel")
    addressee_gp: str | None = Field(default=None, description="Addressed GP name in the clinic")
    urgency_cues: list[str] = Field(
        default_factory=list,
        description="Clinical or administrative urgency cues found in the document",
    )


class PatientCandidate(BaseModel):
    """A scored patient match from clinic.db."""

    patient_id: str
    full_name: str
    dob: str
    score: float
    matched_signals: list[str] = Field(default_factory=list)
    conflicting_signals: list[str] = Field(default_factory=list)


class MatchResult(BaseModel):
    """Outcome of deterministic patient matching against clinic.db."""

    status: Literal["matched", "ambiguous", "unmatched", "conflict"]
    best_patient_id: str | None = None
    best_score: float = 0.0
    candidates: list[PatientCandidate] = Field(default_factory=list)
    matched_signals: list[str] = Field(default_factory=list)
    conflicting_signals: list[str] = Field(default_factory=list)
    collision_detected: bool = False


class UrgencyResult(BaseModel):
    """Outcome of deterministic urgency_guard."""

    is_urgent: bool = False
    reasons: list[str] = Field(default_factory=list)
    matched_rules: list[str] = Field(default_factory=list)
    combined_cues: list[str] = Field(default_factory=list)


RouteDecision = Literal["auto_file", "needs_review", "urgent_review", "duplicate"]
