"""Typed IO models for the research graph."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ResearchInput(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    max_perspectives: int = Field(default=4, ge=1, le=8)


class EvidenceItem(BaseModel):
    id: str
    source: str
    snippet: str
    score: float = 0.0


class Finding(BaseModel):
    claim: str
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: float = 0.0


class VerificationSummaryOut(BaseModel):
    passed: bool
    score: float
    findings: list[str] = Field(default_factory=list)


class ResearchReport(BaseModel):
    question: str
    executive_summary: str
    findings: list[Finding]
    evidence: list[EvidenceItem]
    contradictions: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    verification_summary: VerificationSummaryOut
    partial: bool = False
