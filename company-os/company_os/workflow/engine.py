"""The workflow engine orchestrates agents, memory, approvals, and audit.

Flow:

    plan (CEO) -> execute (specialist) -> review (legal) -> approval gate
        -> [pause for human] -> finalize -> complete

The engine is resumable: it runs up to the approval gate, persists state, and
returns. When a human decision arrives via :meth:`resume_after_approval`, it
continues to finalization. This mirrors a durable workflow without requiring a
queue for the default single-node deployment.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from .. import audit, memory
from ..agents import CEOAgent, ReviewerAgent, get_specialist
from ..constants import (
    ROLE_FINALIZER,
    Department,
    RiskLevel,
    RunStatus,
    StepStatus,
)
from ..llm import ChatMessage, LLMClient, get_llm_client
from ..models import Run, Step

_FINALIZER_SYSTEM = (
    "You are the Finalizer. Synthesize the specialist deliverable and the "
    "reviewer's notes into a single clear, executive-ready result for the requester."
)


class WorkflowEngine:
    """Drives a run through its lifecycle."""

    def __init__(self, session: Session, llm: LLMClient | None = None):
        self.session = session
        self.llm = llm or get_llm_client()
        self.ceo = CEOAgent(self.llm)
        self.reviewer = ReviewerAgent(self.llm)

    # -- Public entrypoints -------------------------------------------------

    def start(self, run: Run) -> Run:
        """Run planning through the approval gate (or to completion)."""
        try:
            self._plan(run)
            self._execute(run)
            self._review(run)
            return self._gate(run)
        except Exception as exc:  # noqa: BLE001 - surface failure into the run
            return self._fail(run, str(exc))

    def resume_after_approval(self, run: Run, *, approved: bool, comment: str | None) -> Run:
        """Continue a paused run after a human decision."""
        if run.status != RunStatus.AWAITING_APPROVAL.value:
            raise ValueError(
                f"Run {run.id} is not awaiting approval (status={run.status})."
            )
        try:
            if not approved:
                run.status = RunStatus.REJECTED.value
                audit.record(
                    self.session,
                    "approval.rejected",
                    f"Human rejected run: {comment or 'no comment'}",
                    run_id=run.id,
                )
                self.session.flush()
                return run

            run.status = RunStatus.APPROVED.value
            audit.record(
                self.session,
                "approval.granted",
                f"Human approved run: {comment or 'no comment'}",
                run_id=run.id,
            )
            self.session.flush()
            return self._finalize(run)
        except Exception as exc:  # noqa: BLE001
            return self._fail(run, str(exc))

    # -- Stages -------------------------------------------------------------

    def _plan(self, run: Run) -> None:
        run.status = RunStatus.PLANNING.value
        self.session.flush()
        audit.record(self.session, "run.planning", "CEO is planning", run_id=run.id)

        context = self._memory_context(run.objective)
        plan = self.ceo.plan(
            run.objective,
            requested_department=run.department,
            context=context,
        )
        run.plan = plan.to_dict()
        # The CEO may re-route to a more suitable department.
        run.department = plan.assigned_department
        self._add_step(
            run,
            role=self.ceo.role,
            title="Plan",
            input=run.objective,
            output=plan.summary + "\n" + "\n".join(f"- {s}" for s in plan.steps),
        )
        memory.remember(
            self.session,
            f"Plan for objective '{run.objective}': {plan.summary}",
            namespace="plans",
            run_id=run.id,
        )
        audit.record(
            self.session,
            "run.planned",
            f"Routed to {run.department}",
            run_id=run.id,
            data=run.plan,
        )
        self.session.flush()

    def _execute(self, run: Run) -> None:
        run.status = RunStatus.EXECUTING.value
        self.session.flush()

        specialist = get_specialist(run.department, self.llm)
        audit.record(
            self.session,
            "run.executing",
            f"{specialist.title} is executing",
            run_id=run.id,
        )
        context = self._memory_context(run.objective)
        steps = (run.plan or {}).get("steps", [])
        result = specialist.execute(run.objective, steps, context=context)
        self._add_step(
            run,
            role=specialist.role,
            title=f"{specialist.title} deliverable",
            input=run.objective,
            output=result.output,
        )
        memory.remember(
            self.session,
            result.output,
            namespace=f"deliverables:{run.department}",
            run_id=run.id,
        )
        audit.record(self.session, "run.executed", "Specialist deliverable produced", run_id=run.id)
        self.session.flush()

    def _review(self, run: Run) -> None:
        run.status = RunStatus.REVIEWING.value
        self.session.flush()
        audit.record(self.session, "run.reviewing", "Reviewer is assessing risk", run_id=run.id)

        draft = self._latest_output(run)
        verdict = self.reviewer.review(run.objective, draft)
        run.review = verdict.to_dict()
        self._add_step(
            run,
            role=self.reviewer.role,
            title="Legal / compliance review",
            input=draft,
            output=(
                f"recommendation={verdict.recommendation}; "
                f"requires_human_approval={verdict.requires_human_approval}; "
                f"notes: {'; '.join(verdict.risk_notes) or 'none'}"
            ),
        )
        audit.record(
            self.session,
            "run.reviewed",
            f"Reviewer recommendation: {verdict.recommendation}",
            run_id=run.id,
            data=run.review,
        )
        self.session.flush()

    def _gate(self, run: Run) -> Run:
        """Decide whether a human approval is required."""
        if self._requires_human_approval(run):
            run.status = RunStatus.AWAITING_APPROVAL.value
            audit.record(
                self.session,
                "approval.required",
                "Run paused for human approval",
                run_id=run.id,
            )
            self.session.flush()
            return run
        audit.record(
            self.session,
            "approval.auto",
            "Auto-approved (below threshold and no reviewer escalation)",
            run_id=run.id,
        )
        run.status = RunStatus.APPROVED.value
        self.session.flush()
        return self._finalize(run)

    def _finalize(self, run: Run) -> Run:
        run.status = RunStatus.FINALIZING.value
        self.session.flush()

        draft = self._latest_specialist_output(run)
        review = run.review or {}
        messages = [
            ChatMessage(role="system", content=_FINALIZER_SYSTEM),
            ChatMessage(
                role="user",
                content=(
                    f"Objective: {run.objective}\n\n"
                    f"Specialist deliverable:\n{draft}\n\n"
                    f"Reviewer notes: {review.get('risk_notes')}\n\n"
                    "Synthesize the final result."
                ),
            ),
        ]
        final = self.llm.complete(messages)
        run.result = final
        self._add_step(
            run,
            role=ROLE_FINALIZER,
            title="Final synthesis",
            input=draft,
            output=final,
        )
        memory.remember(
            self.session,
            final,
            namespace="results",
            key=run.id,
            run_id=run.id,
        )
        run.status = RunStatus.COMPLETED.value
        audit.record(self.session, "run.completed", "Run completed", run_id=run.id)
        self.session.flush()
        return run

    # -- Helpers ------------------------------------------------------------

    def _requires_human_approval(self, run: Run) -> bool:
        # Reviewer escalation always forces a human gate.
        if (run.review or {}).get("requires_human_approval"):
            return True
        if (run.review or {}).get("recommendation") == "reject":
            return True
        # Policy threshold on risk level.
        from ..config import get_settings

        threshold = _risk(get_settings().approval_threshold)
        return _risk(run.risk_level).rank >= threshold.rank

    def _memory_context(self, query: str) -> str | None:
        items = memory.search(self.session, query, limit=5)
        if not items:
            return None
        return "\n".join(f"- {i.content}" for i in items)

    def _add_step(self, run: Run, *, role: str, title: str, input: str, output: str) -> Step:
        index = len(run.steps)
        step = Step(
            run_id=run.id,
            index=index,
            role=role,
            title=title,
            status=StepStatus.COMPLETED.value,
            input=input,
            output=output,
        )
        self.session.add(step)
        run.steps.append(step)
        self.session.flush()
        return step

    def _latest_output(self, run: Run) -> str:
        return run.steps[-1].output if run.steps else ""

    def _latest_specialist_output(self, run: Run) -> str:
        dept_roles = {d.value for d in Department}
        for step in reversed(run.steps):
            if step.role in dept_roles:
                return step.output or ""
        return self._latest_output(run)

    def _fail(self, run: Run, message: str) -> Run:
        run.status = RunStatus.FAILED.value
        run.error = message
        audit.record(self.session, "run.failed", message, run_id=run.id)
        self.session.flush()
        return run


def _risk(value: str) -> RiskLevel:
    try:
        return RiskLevel(value.lower())
    except ValueError:
        return RiskLevel.MEDIUM
