"""A stateless local worker that drives a run to a terminal state.

The worker embodies the contract every worker follows: lease ready nodes, execute
each with the configured executor, and submit the output. It makes no state
decisions of its own — retries, verification, and termination all belong to the
control plane. Any expired lease it happens to lose is simply re-leased on the
next pass.
"""

from __future__ import annotations

from dataclasses import dataclass

from .executors import DeterministicExecutor, Executor
from .service import ControlPlane


@dataclass
class WorkerReport:
    run_status: str
    completed: int
    failed: int
    iterations: int


def run_worker(
    plane: ControlPlane,
    run_id: str,
    worker_id: str = "worker-local",
    executor: Executor | None = None,
    lease_limit: int = 16,
    max_iterations: int = 10_000,
) -> WorkerReport:
    """Lease-execute-submit until the run finishes or no work remains.

    Returns a report of what happened. ``max_iterations`` is a safety valve so a
    misconfigured graph can never spin forever.
    """
    executor = executor or DeterministicExecutor()
    completed = 0
    failed = 0
    iterations = 0

    while iterations < max_iterations:
        iterations += 1
        run = plane.get_run(run_id)
        if run.status != "running":
            return WorkerReport(run.status, completed, failed, iterations)

        leased = plane.lease(run_id, worker_id, limit=lease_limit)
        if not leased:
            # Nothing runnable right now. For a single synchronous worker this
            # means the run is terminal (or wedged); re-read and report.
            run = plane.get_run(run_id)
            return WorkerReport(run.status, completed, failed, iterations)

        for node in leased:
            try:
                output = executor.execute(
                    node.type, node.key, node.input, node.upstream
                )
            except Exception as exc:  # executor crash -> report to the plane
                plane.fail(run_id, node.key, worker_id, error=repr(exc))
                failed += 1
                continue
            result = plane.complete(
                run_id,
                node.key,
                worker_id,
                output=output,
                evidence={"source": "local-worker", "worker_id": worker_id},
            )
            if result.verified:
                completed += 1
            else:
                failed += 1

    return WorkerReport(plane.get_run(run_id).status, completed, failed, iterations)
