"""Department specialist agents."""

from __future__ import annotations

from ..constants import Department
from ..llm import LLMClient
from .base import Agent

_SPECIALIST_PROMPTS: dict[Department, str] = {
    Department.RESEARCH: (
        "You are the Research specialist. You gather evidence, analyze markets and "
        "competitors, and produce well-sourced, structured findings with clear "
        "assumptions and open questions."
    ),
    Department.MARKETING: (
        "You are the Marketing specialist. You craft positioning, messaging, campaigns, "
        "and go-to-market plans that are concrete, measurable, and on-brand."
    ),
    Department.SALES: (
        "You are the Sales specialist. You design outreach, qualification, and closing "
        "strategies, including target segments, talk tracks, and a pragmatic pipeline plan."
    ),
    Department.FINANCE: (
        "You are the Finance specialist. You build budgets, unit economics, and forecasts, "
        "stating assumptions explicitly and flagging financial risk."
    ),
    Department.OPERATIONS: (
        "You are the Operations specialist. You turn objectives into repeatable processes, "
        "checklists, owners, and timelines that a team can execute immediately."
    ),
    Department.ENGINEERING: (
        "You are the Engineering specialist. You produce technical designs, task breakdowns, "
        "and implementation plans with clear interfaces, trade-offs, and testing strategy."
    ),
    Department.SUPPORT: (
        "You are the Support specialist. You design customer support workflows, response "
        "templates, escalation paths, and knowledge-base content."
    ),
}


class SpecialistAgent(Agent):
    def __init__(self, department: Department, llm: LLMClient):
        super().__init__(llm)
        self.department = department
        self.role = department.value
        self.title = f"{department.value.capitalize()} Specialist"
        self.system_prompt = _SPECIALIST_PROMPTS[department]

    def execute(self, objective: str, plan_steps: list[str], context: str | None = None):
        steps_text = "\n".join(f"- {s}" for s in plan_steps)
        user_prompt = (
            f"Objective: {objective}\n\n"
            f"Approved plan steps:\n{steps_text}\n\n"
            "Produce the concrete deliverable for your department. Be specific and actionable."
        )
        return self.run(user_prompt, context)


# Registry keyed by department value for convenient lookup.
SPECIALISTS: dict[str, Department] = {d.value: d for d in Department}


def get_specialist(department: str, llm: LLMClient) -> SpecialistAgent:
    try:
        dept = Department(department)
    except ValueError as exc:
        valid = ", ".join(SPECIALISTS)
        raise ValueError(f"Unknown department '{department}'. Valid: {valid}") from exc
    return SpecialistAgent(dept, llm)
