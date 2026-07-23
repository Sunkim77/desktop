"""CEO / router agent: turns an objective into an executable plan."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from ..constants import Department
from .base import Agent

_DEPARTMENTS = ", ".join(d.value for d in Department)

SYSTEM_PROMPT = f"""You are the CEO and router of an autonomous company.
Given a business objective, you produce a concise execution plan and route the
work to exactly one specialist department: {_DEPARTMENTS}.

Return JSON only, with this shape:
{{
  "summary": "one sentence summary of the plan",
  "assigned_department": "<one of the departments>",
  "steps": ["step 1", "step 2", "..."]
}}
Do not include any prose outside the JSON object."""


@dataclass
class Plan:
    summary: str
    assigned_department: str
    steps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "summary": self.summary,
            "assigned_department": self.assigned_department,
            "steps": self.steps,
        }


class CEOAgent(Agent):
    role = "ceo"
    title = "CEO / Router"
    system_prompt = SYSTEM_PROMPT

    def plan(
        self,
        objective: str,
        *,
        requested_department: str,
        context: str | None = None,
    ) -> Plan:
        user_prompt = (
            "Create the plan. Return JSON.\n"
            f"Objective: {objective}\n"
            f"Department: {requested_department}\n"
        )
        result = self.run(user_prompt, context)
        return self._parse(
            result.output,
            fallback_department=requested_department,
            objective=objective,
        )

    @staticmethod
    def _parse(raw: str, *, fallback_department: str, objective: str) -> Plan:
        data = _loads_lenient(raw)
        if not isinstance(data, dict):
            data = {}
        department = str(data.get("assigned_department") or fallback_department).lower().strip()
        if department not in {d.value for d in Department}:
            department = fallback_department
        steps = data.get("steps")
        if not isinstance(steps, list) or not steps:
            steps = [f"Draft the deliverable for: {objective}", "Review", "Finalize"]
        summary = str(data.get("summary") or f"Plan to achieve: {objective}")
        return Plan(summary=summary, assigned_department=department, steps=[str(s) for s in steps])


def _loads_lenient(raw: str) -> object:
    """Parse JSON, tolerating surrounding prose or code fences."""
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            return None
    return None
