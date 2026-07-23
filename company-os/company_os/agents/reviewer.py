"""Reviewer agent: legal/compliance review and approval recommendation."""

from __future__ import annotations

from dataclasses import dataclass, field

from .base import Agent
from .ceo import _loads_lenient

SYSTEM_PROMPT = """You are the Legal and Compliance reviewer for an autonomous company.
You review a draft deliverable for legal, regulatory, brand, and factual risk.

Return JSON only, with this shape:
{
  "recommendation": "approve" | "revise" | "reject",
  "risk_notes": ["short note", "..."],
  "requires_human_approval": true | false,
  "confidence": 0.0-1.0
}
Recommend human approval whenever the work carries meaningful external, legal,
or financial exposure. Do not include any prose outside the JSON object."""


@dataclass
class ReviewVerdict:
    recommendation: str
    risk_notes: list[str] = field(default_factory=list)
    requires_human_approval: bool = False
    confidence: float = 0.5

    def to_dict(self) -> dict:
        return {
            "recommendation": self.recommendation,
            "risk_notes": self.risk_notes,
            "requires_human_approval": self.requires_human_approval,
            "confidence": self.confidence,
        }


class ReviewerAgent(Agent):
    role = "legal-review"
    title = "Legal / Compliance Reviewer"
    system_prompt = SYSTEM_PROMPT

    def review(self, objective: str, draft: str, context: str | None = None) -> ReviewVerdict:
        user_prompt = (
            f"Objective: {objective}\n\n"
            f"Draft deliverable to review:\n{draft}\n\n"
            "Assess legal/compliance risk. Return JSON."
        )
        result = self.run(user_prompt, context)
        return self._parse(result.output)

    @staticmethod
    def _parse(raw: str) -> ReviewVerdict:
        data = _loads_lenient(raw)
        if not isinstance(data, dict):
            # Conservative fallback: require human approval when unparseable.
            return ReviewVerdict(
                recommendation="revise",
                risk_notes=["Reviewer output could not be parsed; defaulting to human approval."],
                requires_human_approval=True,
                confidence=0.0,
            )
        recommendation = str(data.get("recommendation") or "revise").lower().strip()
        if recommendation not in {"approve", "revise", "reject"}:
            recommendation = "revise"
        notes = data.get("risk_notes")
        if not isinstance(notes, list):
            notes = [str(notes)] if notes else []
        requires = bool(data.get("requires_human_approval", False))
        try:
            confidence = float(data.get("confidence", 0.5))
        except (TypeError, ValueError):
            confidence = 0.5
        confidence = min(max(confidence, 0.0), 1.0)
        return ReviewVerdict(
            recommendation=recommendation,
            risk_notes=[str(n) for n in notes],
            requires_human_approval=requires,
            confidence=confidence,
        )
