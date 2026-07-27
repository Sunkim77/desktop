"""The control plane: the single owner of workflow state transitions.

Everything that changes a run happens here, inside a transaction:

- Creating a run materialises the validated graph into nodes, dependency edges,
  and an initial readiness pass (nodes with no upstreams start ``ready``).
- Leasing atomically claims ready (or lease-expired) nodes for one worker, using
  ``SELECT ... FOR UPDATE SKIP LOCKED`` on PostgreSQL.
- Completing a node runs the deterministic verification gate and then owns the
  decision to accept, retry (subject to per-node retries and the run-level
  attempt budget), or fail — recomputing downstream readiness and the run's
  terminal state as a consequence.

Workers are stateless: they lease, execute, and submit. They never decide
whether their own output is correct, nor when the run is done.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .db import supports_skip_locked
from .models import (
    Artifact,
    Attempt,
    AttemptStatus,
    Dependency,
    Event,
    Node,
    NodeStatus,
    Run,
    RunStatus,
    utcnow,
)
from .scheduler import NodeView, newly_ready, terminal_run_status
from .spec import GraphSpec
from .verification import verify


class ControlPlaneError(Exception):
    """Base class for control-plane errors."""


class NotFoundError(ControlPlaneError):
    pass


class LeaseError(ControlPlaneError):
    """Raised when a worker submits against a node it does not hold."""


# --- Read-model dataclasses returned across the API boundary ----------------


@dataclass
class NodeState:
    key: str
    type: str
    status: str
    retries_used: int
    max_retries: int
    leased_by: str | None
    output: dict[str, Any] | None


@dataclass
class RunView:
    id: str
    name: str
    status: str
    attempt_budget: int
    attempts_used: int
    nodes: list[NodeState] = field(default_factory=list)


@dataclass
class LeasedNode:
    key: str
    type: str
    input: dict[str, Any]
    upstream: dict[str, dict[str, Any]]
    verifier: dict[str, Any] | None
    attempt_number: int
    lease_expires_at: str


@dataclass
class CompletionResult:
    node_key: str
    node_status: str
    run_status: str
    verified: bool
    reason: str
    retry_scheduled: bool


def _new_id() -> str:
    return uuid.uuid4().hex


def _digest(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


class ControlPlane:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        engine: Engine,
        lease_ttl_seconds: int = 30,
    ) -> None:
        self._sf = session_factory
        self._engine = engine
        self._lease_ttl = lease_ttl_seconds
        self._skip_locked = supports_skip_locked(engine)

    # -- Run creation --------------------------------------------------------

    def create_run(self, spec_data: dict[str, Any]) -> RunView:
        """Validate a spec and materialise it as a run with an initial readiness pass."""
        spec = GraphSpec.parse(spec_data)
        run_id = _new_id()
        with self._sf.begin() as session:
            run = Run(
                id=run_id,
                name=spec.name,
                status=RunStatus.running,
                spec=spec.model_dump(),
                attempt_budget=spec.attempt_budget,
                attempts_used=0,
            )
            session.add(run)

            for node_spec in spec.nodes:
                has_deps = bool(node_spec.depends_on)
                session.add(
                    Node(
                        id=_new_id(),
                        run_id=run_id,
                        key=node_spec.key,
                        type=node_spec.type,
                        input=node_spec.input,
                        verifier=(
                            node_spec.verifier.model_dump()
                            if node_spec.verifier
                            else None
                        ),
                        max_retries=node_spec.max_retries,
                        status=(
                            NodeStatus.blocked if has_deps else NodeStatus.ready
                        ),
                    )
                )
                for dep in node_spec.depends_on:
                    session.add(
                        Dependency(
                            id=_new_id(),
                            run_id=run_id,
                            node_key=node_spec.key,
                            depends_on_key=dep,
                        )
                    )

            self._record_event(session, run_id, None, "run_created", {"name": spec.name})
        return self.get_run(run_id)

    # -- Reads ---------------------------------------------------------------

    def get_run(self, run_id: str) -> RunView:
        with self._sf() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise NotFoundError(f"run {run_id!r} not found")
            nodes = self._nodes_for(session, run_id)
            return RunView(
                id=run.id,
                name=run.name,
                status=run.status.value,
                attempt_budget=run.attempt_budget,
                attempts_used=run.attempts_used,
                nodes=[
                    NodeState(
                        key=n.key,
                        type=n.type,
                        status=n.status.value,
                        retries_used=n.retries_used,
                        max_retries=n.max_retries,
                        leased_by=n.leased_by,
                        output=n.output,
                    )
                    for n in nodes
                ],
            )

    def list_events(self, run_id: str) -> list[dict[str, Any]]:
        with self._sf() as session:
            if session.get(Run, run_id) is None:
                raise NotFoundError(f"run {run_id!r} not found")
            rows = session.scalars(
                select(Event).where(Event.run_id == run_id).order_by(Event.created_at, Event.id)
            ).all()
            return [
                {
                    "id": e.id,
                    "node_key": e.node_key,
                    "type": e.type,
                    "data": e.data,
                    "created_at": e.created_at.isoformat(),
                }
                for e in rows
            ]

    # -- Leasing -------------------------------------------------------------

    def lease(self, run_id: str, worker_id: str, limit: int = 1) -> list[LeasedNode]:
        """Atomically claim up to ``limit`` runnable nodes for ``worker_id``.

        A node is runnable if it is ``ready`` or if it was ``leased`` but the
        lease has expired (its previous holder is presumed dead). On PostgreSQL
        the selection uses ``FOR UPDATE SKIP LOCKED`` so concurrent workers never
        block on or double-claim the same rows.
        """
        if limit < 1:
            return []
        leased: list[LeasedNode] = []
        with self._sf.begin() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise NotFoundError(f"run {run_id!r} not found")
            if run.status is not RunStatus.running:
                return []

            now = utcnow()
            stmt = (
                select(Node)
                .where(Node.run_id == run_id)
                .where(
                    (Node.status == NodeStatus.ready)
                    | (
                        (Node.status == NodeStatus.leased)
                        & (Node.lease_expires_at < now)
                    )
                )
                .order_by(Node.created_at, Node.id)
                .limit(limit)
            )
            if self._skip_locked:
                stmt = stmt.with_for_update(skip_locked=True)

            candidates = session.scalars(stmt).all()
            expires = now + timedelta(seconds=self._lease_ttl)
            for node in candidates:
                reclaimed = node.status is NodeStatus.leased
                node.status = NodeStatus.leased
                node.leased_by = worker_id
                node.lease_expires_at = expires
                event_type = "lease_reclaimed" if reclaimed else "leased"
                self._record_event(
                    session, run_id, node.key, event_type, {"worker_id": worker_id}
                )
                leased.append(
                    LeasedNode(
                        key=node.key,
                        type=node.type,
                        input=node.input or {},
                        upstream=self._upstream_outputs(session, run_id, node.key),
                        verifier=node.verifier,
                        attempt_number=node.retries_used + 1,
                        lease_expires_at=expires.isoformat(),
                    )
                )
        return leased

    # -- Completion ----------------------------------------------------------

    def complete(
        self,
        run_id: str,
        node_key: str,
        worker_id: str,
        output: dict[str, Any],
        evidence: dict[str, Any] | None = None,
    ) -> CompletionResult:
        """Submit a leased node's output; the plane verifies and decides its fate."""
        with self._sf.begin() as session:
            run, node = self._locked_run_and_node(session, run_id, node_key)
            self._assert_holds_lease(node, worker_id)

            result = verify(node.verifier, output)
            attempt_number = node.retries_used + 1

            if result.ok:
                node.status = NodeStatus.succeeded
                node.output = output
                node.leased_by = None
                node.lease_expires_at = None
                session.add(
                    Attempt(
                        id=_new_id(),
                        run_id=run_id,
                        node_key=node_key,
                        attempt_number=attempt_number,
                        worker_id=worker_id,
                        status=AttemptStatus.succeeded,
                        finished_at=utcnow(),
                    )
                )
                session.add(
                    Artifact(
                        id=_new_id(),
                        run_id=run_id,
                        node_key=node_key,
                        output=output,
                        evidence=evidence,
                        digest=_digest(output),
                    )
                )
                self._record_event(
                    session, run_id, node_key, "node_succeeded", {"reason": result.reason}
                )
                self._recompute_readiness(session, run_id)
                run_status = self._finalize_run(session, run)
                return CompletionResult(
                    node_key=node_key,
                    node_status=node.status.value,
                    run_status=run_status.value,
                    verified=True,
                    reason=result.reason,
                    retry_scheduled=False,
                )

            # Verification failed: record the attempt and decide retry vs. fail.
            retry = self._apply_failure(
                session, run, node, worker_id, attempt_number, result.reason,
                verification=True,
            )
            run_status = self._finalize_run(session, run)
            return CompletionResult(
                node_key=node_key,
                node_status=node.status.value,
                run_status=run_status.value,
                verified=False,
                reason=result.reason,
                retry_scheduled=retry,
            )

    def fail(
        self,
        run_id: str,
        node_key: str,
        worker_id: str,
        error: str,
    ) -> CompletionResult:
        """Report an executor-side failure (crash, timeout) for a leased node."""
        with self._sf.begin() as session:
            run, node = self._locked_run_and_node(session, run_id, node_key)
            self._assert_holds_lease(node, worker_id)
            attempt_number = node.retries_used + 1
            retry = self._apply_failure(
                session, run, node, worker_id, attempt_number, error,
                verification=False,
            )
            run_status = self._finalize_run(session, run)
            return CompletionResult(
                node_key=node_key,
                node_status=node.status.value,
                run_status=run_status.value,
                verified=False,
                reason=error,
                retry_scheduled=retry,
            )

    # -- Internal helpers ----------------------------------------------------

    def _apply_failure(
        self,
        session: Session,
        run: Run,
        node: Node,
        worker_id: str,
        attempt_number: int,
        reason: str,
        verification: bool,
    ) -> bool:
        """Record a failed attempt and either reschedule the node or fail it.

        A retry is granted only when the node has per-node retries remaining *and*
        the run's shared attempt budget has room. Each granted retry consumes one
        unit of the run-level budget, so the budget bounds total retries run-wide
        even if individual nodes would allow more.
        """
        session.add(
            Attempt(
                id=_new_id(),
                run_id=run.id,
                node_key=node.key,
                attempt_number=attempt_number,
                worker_id=worker_id,
                status=AttemptStatus.failed,
                error=reason,
                finished_at=utcnow(),
            )
        )
        node.retries_used += 1
        node.leased_by = None
        node.lease_expires_at = None

        has_node_retries = node.retries_used <= node.max_retries
        has_budget = run.attempts_used < run.attempt_budget
        event_kind = "verification_failed" if verification else "execution_failed"

        if has_node_retries and has_budget:
            run.attempts_used += 1
            node.status = NodeStatus.ready
            self._record_event(
                session,
                run.id,
                node.key,
                event_kind,
                {
                    "reason": reason,
                    "attempt": attempt_number,
                    "retry_scheduled": True,
                    "attempts_used": run.attempts_used,
                },
            )
            return True

        node.status = NodeStatus.failed
        node.output = None
        self._record_event(
            session,
            run.id,
            node.key,
            "node_failed",
            {
                "reason": reason,
                "attempt": attempt_number,
                "budget_exhausted": not has_budget,
                "retries_exhausted": not has_node_retries,
            },
        )
        return False

    def _recompute_readiness(self, session: Session, run_id: str) -> None:
        nodes = self._nodes_for(session, run_id)
        deps = self._dependency_map(session, run_id)
        views = [NodeView(key=n.key, status=n.status) for n in nodes]
        ready_keys = set(newly_ready(views, deps))
        if not ready_keys:
            return
        by_key = {n.key: n for n in nodes}
        for key in ready_keys:
            node = by_key[key]
            node.status = NodeStatus.ready
            self._record_event(session, run_id, key, "node_ready", {})

    def _finalize_run(self, session: Session, run: Run) -> RunStatus:
        if run.status is not RunStatus.running:
            return run.status
        nodes = self._nodes_for(session, run.id)
        views = [NodeView(key=n.key, status=n.status) for n in nodes]
        terminal = terminal_run_status(views)
        if terminal is not None:
            run.status = terminal
            self._record_event(
                session, run.id, None, f"run_{terminal.value}", {}
            )
        return run.status

    def _locked_run_and_node(
        self, session: Session, run_id: str, node_key: str
    ) -> tuple[Run, Node]:
        run = session.get(Run, run_id)
        if run is None:
            raise NotFoundError(f"run {run_id!r} not found")
        stmt = (
            select(Node)
            .where(Node.run_id == run_id, Node.key == node_key)
            .limit(1)
        )
        if self._skip_locked:
            stmt = stmt.with_for_update()
        node = session.scalars(stmt).first()
        if node is None:
            raise NotFoundError(f"node {node_key!r} not found in run {run_id!r}")
        return run, node

    @staticmethod
    def _assert_holds_lease(node: Node, worker_id: str) -> None:
        if node.status is not NodeStatus.leased:
            raise LeaseError(
                f"node {node.key!r} is {node.status.value}, not leased"
            )
        if node.leased_by != worker_id:
            raise LeaseError(
                f"node {node.key!r} is leased by {node.leased_by!r}, not {worker_id!r}"
            )
        if node.lease_expires_at is not None and node.lease_expires_at < utcnow():
            raise LeaseError(f"lease on node {node.key!r} has expired")

    def _nodes_for(self, session: Session, run_id: str) -> list[Node]:
        return list(
            session.scalars(
                select(Node).where(Node.run_id == run_id).order_by(Node.created_at, Node.id)
            ).all()
        )

    def _dependency_map(self, session: Session, run_id: str) -> dict[str, list[str]]:
        rows = session.scalars(
            select(Dependency).where(Dependency.run_id == run_id)
        ).all()
        deps: dict[str, list[str]] = {}
        for row in rows:
            deps.setdefault(row.node_key, []).append(row.depends_on_key)
        return deps

    def _upstream_outputs(
        self, session: Session, run_id: str, node_key: str
    ) -> dict[str, dict[str, Any]]:
        deps = self._dependency_map(session, run_id).get(node_key, [])
        if not deps:
            return {}
        rows = session.scalars(
            select(Node).where(Node.run_id == run_id, Node.key.in_(deps))
        ).all()
        return {n.key: (n.output or {}) for n in rows if n.status is NodeStatus.succeeded}

    def _record_event(
        self,
        session: Session,
        run_id: str,
        node_key: str | None,
        event_type: str,
        data: dict[str, Any],
    ) -> None:
        session.add(
            Event(
                id=_new_id(),
                run_id=run_id,
                node_key=node_key,
                type=event_type,
                data=data,
            )
        )
