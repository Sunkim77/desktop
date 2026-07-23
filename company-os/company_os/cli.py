"""A small CLI to run a workflow end-to-end without the HTTP server.

Useful for demos and debugging:

    python -m company_os.cli "Launch a newsletter" --department marketing --risk low
"""

from __future__ import annotations

import argparse
import json
import sys

from .constants import Department, RiskLevel, RunStatus
from .db import init_db, session_scope
from .models import Run
from .workflow import WorkflowEngine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a Company OS workflow.")
    parser.add_argument("objective", help="The business objective to achieve.")
    parser.add_argument(
        "--department",
        default=Department.OPERATIONS.value,
        choices=[d.value for d in Department],
    )
    parser.add_argument(
        "--risk",
        default=RiskLevel.MEDIUM.value,
        choices=[r.value for r in RiskLevel],
    )
    parser.add_argument(
        "--approve",
        action="store_true",
        help="Auto-approve if the run pauses at the human gate.",
    )
    args = parser.parse_args(argv)

    init_db()
    with session_scope() as session:
        run = Run(
            objective=args.objective,
            department=args.department,
            risk_level=args.risk,
        )
        session.add(run)
        session.flush()

        engine = WorkflowEngine(session)
        engine.start(run)

        if run.status == RunStatus.AWAITING_APPROVAL.value and args.approve:
            engine.resume_after_approval(run, approved=True, comment="CLI auto-approval")

        _print_run(run)
        return 0 if run.status != RunStatus.FAILED.value else 1


def _print_run(run: Run) -> None:
    print(f"\nRun {run.id} -> {run.status}")
    print(f"Objective : {run.objective}")
    print(f"Department: {run.department}")
    if run.plan:
        print("Plan      :", json.dumps(run.plan, indent=2))
    print("\nSteps:")
    for step in run.steps:
        print(f"  [{step.index}] {step.role}: {step.title}")
    if run.review:
        print("\nReview:", json.dumps(run.review, indent=2))
    if run.result:
        print("\nResult:\n" + run.result)
    if run.error:
        print("\nError:", run.error, file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
