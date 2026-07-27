"""L4 execution surface: OpenClaw sub-agent fan-out for STORM-OS perspectives.

Design constraints encoded here (from OpenClaw runtime semantics):

  * Sub-agents inherit no conversation history -- ``PerspectiveIntent.instruction``
    must be self-contained. This is load-bearing for STORM: perspectives that can
    see each other's reasoning turn contradiction analysis into echo measurement.
  * ``spawn`` is non-blocking and returns a run id; completion arrives later with
    a runtime-derived status. Status is NEVER parsed from model output.
  * Depth limit 2: a depth-2 worker cannot spawn further children.
  * Default cap of 5 active children per agent session; fan-out is batched.
  * Cost scales linearly with fan-out; workers may run on a cheaper model than
    the orchestrator.

The convergence gate deliberately does NOT live in OpenClaw. OpenClaw's
aggregation is announce-shaped and scoped per requester run; the gate here
decides over typed dossiers and treats runtime status as one input, not the
verdict.

Wiring (LangGraph)::

    graph = StateGraph(StormState)
    graph.add_node("fanout", make_fanout_node(rail))
    graph.add_node("gate", make_gate_node(GatePolicy()))
    graph.add_edge("fanout", "gate")
    graph.add_conditional_edges("gate", route_on_decision,
                                {"continue": "fanout", "converged": END, "abort": END})
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any, Protocol, TypedDict

__all__ = [
    "Claim",
    "ConvergenceReport",
    "Dossier",
    "FanoutLimits",
    "GateDecision",
    "GatePolicy",
    "OpenClawGateway",
    "OpenClawPerspectiveRail",
    "PerspectiveIntent",
    "PerspectiveResult",
    "PolicyVerdict",
    "ResolvedSpawn",
    "RunOutcome",
    "RunStatus",
    "StormState",
    "evaluate_convergence",
    "make_fanout_node",
    "make_gate_node",
    "route_on_decision",
]


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class RailError(RuntimeError):
    """Base for rail-level failures."""


class DepthLimitExceeded(RailError):
    """Refused to spawn because OpenClaw's depth-2 ceiling would be breached."""


class BudgetExhausted(RailError):
    """BudgetGovernor declined the reservation for a batch."""


# --------------------------------------------------------------------------
# L3 envelopes: Intent -> ResolvedCall -> Result
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PerspectiveIntent:
    """What we want a single perspective to investigate.

    ``instruction`` must be self-contained: the sub-agent receives this and
    nothing else. Do not rely on orchestrator context leaking through.
    """

    topic: str
    perspective_id: str
    stance: str
    instruction: str
    round_index: int = 0
    model_hint: str | None = None

    def __post_init__(self) -> None:
        if not self.perspective_id:
            raise ValueError("perspective_id must be non-empty")
        if not self.instruction.strip():
            raise ValueError("instruction must be self-contained and non-empty")


@dataclass(frozen=True, slots=True)
class ResolvedSpawn:
    """A policy-checked, budget-reserved spawn ready for the gateway."""

    intent: PerspectiveIntent
    agent_id: str
    depth: int
    model: str
    thinking: str | None
    timeout_s: int
    dry_run: bool
    estimate_usd: float


class RunStatus(StrEnum):
    """Mirrors OpenClaw runtime outcome signals. Never inferred from text."""

    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class RunOutcome:
    run_id: str
    status: RunStatus
    result_text: str = ""
    cost_usd: float = 0.0
    duration_s: float = 0.0


@dataclass(frozen=True, slots=True)
class Claim:
    claim_id: str
    text: str
    source_url: str | None = None
    confidence: float = 0.5


@dataclass(frozen=True, slots=True)
class Dossier:
    perspective_id: str
    round_index: int
    claims: tuple[Claim, ...] = ()
    open_questions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PerspectiveResult:
    """Terminal envelope. ``admitted`` is the only thing downstream may trust."""

    intent: PerspectiveIntent
    outcome: RunOutcome
    dossier: Dossier | None = None
    admitted: bool = False
    quarantine_reason: str | None = None


# --------------------------------------------------------------------------
# Protocol seams
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PolicyVerdict:
    allowed: bool
    reason: str = ""


class PolicyEngine(Protocol):
    def check(self, spawn: ResolvedSpawn) -> PolicyVerdict: ...


class BudgetGovernor(Protocol):
    def reserve(self, estimate_usd: float) -> bool: ...
    def settle(self, actual_usd: float) -> None: ...
    def remaining_usd(self) -> float: ...


class TelemetrySink(Protocol):
    def emit(self, event: str, /, **fields: Any) -> None: ...


class OpenClawGateway(Protocol):
    """Seam over ``sessions_spawn`` / run polling.

    ``spawn`` returns a run id immediately; ``poll`` returns ``None`` while the
    run is still in flight.
    """

    def spawn(self, spawn: ResolvedSpawn) -> str: ...
    def poll(self, run_id: str) -> RunOutcome | None: ...
    def cancel(self, run_id: str) -> None: ...


class _NullPolicy:
    def check(self, spawn: ResolvedSpawn) -> PolicyVerdict:
        return PolicyVerdict(allowed=True)


class _NullBudget:
    def reserve(self, estimate_usd: float) -> bool:
        return True

    def settle(self, actual_usd: float) -> None:
        pass

    def remaining_usd(self) -> float:
        return float("inf")


class _NullTelemetry:
    def emit(self, event: str, /, **fields: Any) -> None:
        pass


# --------------------------------------------------------------------------
# Limits
# --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FanoutLimits:
    """OpenClaw ceilings plus local throttles.

    ``max_children_per_agent`` mirrors ``maxChildrenPerAgent``; ``max_depth``
    mirrors the hard depth-2 ceiling and is not configurable upward.
    """

    max_children_per_agent: int = 5
    max_depth: int = 2
    per_run_timeout_s: int = 900
    poll_interval_s: float = 2.0
    worker_model: str = "claude-haiku-4-5"
    worker_thinking: str | None = None
    estimate_usd_per_run: float = 0.15

    def batch_size(self) -> int:
        return max(1, self.max_children_per_agent)


# --------------------------------------------------------------------------
# The rail
# --------------------------------------------------------------------------


class OpenClawPerspectiveRail:
    """Fans STORM perspectives out to OpenClaw sub-agents and admits results.

    Dry-run is the default: ``fan_out`` will resolve, policy-check and emit
    telemetry for every intent without touching the gateway unless the caller
    explicitly passes ``dry_run=False``.
    """

    def __init__(
        self,
        gateway: OpenClawGateway,
        *,
        policy: PolicyEngine | None = None,
        budget: BudgetGovernor | None = None,
        telemetry: TelemetrySink | None = None,
        limits: FanoutLimits | None = None,
        agent_id: str = "storm-perspective",
        dry_run: bool = True,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._gateway = gateway
        self._policy = policy or _NullPolicy()
        self._budget = budget or _NullBudget()
        self._telemetry = telemetry or _NullTelemetry()
        self._limits = limits or FanoutLimits()
        self._agent_id = agent_id
        self._dry_run = dry_run
        self._clock = clock
        self._sleep = sleep

    # -- resolution ------------------------------------------------------

    def resolve(self, intent: PerspectiveIntent, *, depth: int) -> ResolvedSpawn:
        limits = self._limits
        if depth >= limits.max_depth:
            raise DepthLimitExceeded(
                f"depth {depth} would breach OpenClaw's depth-{limits.max_depth} "
                f"ceiling; perspective {intent.perspective_id!r} cannot delegate "
                "further. Flatten the graph instead."
            )
        return ResolvedSpawn(
            intent=intent,
            agent_id=f"{self._agent_id}:{intent.perspective_id}",
            depth=depth + 1,
            model=intent.model_hint or limits.worker_model,
            thinking=limits.worker_thinking,
            timeout_s=limits.per_run_timeout_s,
            dry_run=self._dry_run,
            estimate_usd=limits.estimate_usd_per_run,
        )

    # -- fan-out ---------------------------------------------------------

    def fan_out(
        self,
        intents: Sequence[PerspectiveIntent],
        *,
        parent_depth: int = 0,
        dry_run: bool | None = None,
    ) -> list[PerspectiveResult]:
        """Spawn every intent in child-cap-sized batches and gather outcomes.

        Never raises on an individual perspective failure -- a failed or
        timed-out run comes back quarantined so the gate can see the hole.
        """
        effective_dry_run = self._dry_run if dry_run is None else dry_run
        results: list[PerspectiveResult] = []

        for batch in _chunk(intents, self._limits.batch_size()):
            resolved = [self.resolve(i, depth=parent_depth) for i in batch]
            resolved = [replace(r, dry_run=effective_dry_run) for r in resolved]
            results.extend(self._run_batch(resolved))

        admitted = sum(1 for r in results if r.admitted)
        self._telemetry.emit(
            "storm.fanout.complete",
            requested=len(intents),
            admitted=admitted,
            quarantined=len(results) - admitted,
            dry_run=effective_dry_run,
        )
        return results

    def _run_batch(self, batch: Sequence[ResolvedSpawn]) -> list[PerspectiveResult]:
        cleared: list[ResolvedSpawn] = []
        results: list[PerspectiveResult] = []

        for spawn in batch:
            verdict = self._policy.check(spawn)
            if not verdict.allowed:
                self._telemetry.emit(
                    "storm.spawn.rejected",
                    perspective_id=spawn.intent.perspective_id,
                    reason=verdict.reason,
                )
                results.append(
                    _quarantine(spawn.intent, RunStatus.FAILED, f"policy: {verdict.reason}")
                )
                continue
            cleared.append(spawn)

        if not cleared:
            return results

        estimate = sum(s.estimate_usd for s in cleared)
        if not self._budget.reserve(estimate):
            self._telemetry.emit(
                "storm.batch.budget_declined",
                estimate_usd=estimate,
                remaining_usd=self._budget.remaining_usd(),
                size=len(cleared),
            )
            results.extend(
                _quarantine(s.intent, RunStatus.FAILED, "budget: reservation declined")
                for s in cleared
            )
            return results

        if cleared and cleared[0].dry_run:
            for spawn in cleared:
                self._telemetry.emit(
                    "storm.spawn.dry_run",
                    perspective_id=spawn.intent.perspective_id,
                    model=spawn.model,
                    depth=spawn.depth,
                )
                results.append(
                    _quarantine(spawn.intent, RunStatus.UNKNOWN, "dry_run: not dispatched")
                )
            self._budget.settle(0.0)
            return results

        in_flight: dict[str, ResolvedSpawn] = {}
        for spawn in cleared:
            run_id = self._gateway.spawn(spawn)
            in_flight[run_id] = spawn
            self._telemetry.emit(
                "storm.spawn.dispatched",
                perspective_id=spawn.intent.perspective_id,
                run_id=run_id,
                model=spawn.model,
                depth=spawn.depth,
            )

        results.extend(self._gather(in_flight))
        return results

    def _gather(self, in_flight: dict[str, ResolvedSpawn]) -> list[PerspectiveResult]:
        deadline = self._clock() + max(s.timeout_s for s in in_flight.values())
        pending = dict(in_flight)
        results: list[PerspectiveResult] = []
        actual_cost = 0.0

        while pending:
            for run_id in list(pending):
                outcome = self._gateway.poll(run_id)
                if outcome is None:
                    continue
                spawn = pending.pop(run_id)
                actual_cost += outcome.cost_usd
                results.append(self._admit(spawn, outcome))

            if not pending:
                break
            if self._clock() >= deadline:
                for run_id, spawn in pending.items():
                    self._gateway.cancel(run_id)
                    self._telemetry.emit(
                        "storm.run.timeout",
                        perspective_id=spawn.intent.perspective_id,
                        run_id=run_id,
                    )
                    results.append(
                        _quarantine(
                            spawn.intent,
                            RunStatus.TIMED_OUT,
                            "gather deadline exceeded",
                            run_id=run_id,
                        )
                    )
                break
            self._sleep(self._limits.poll_interval_s)

        self._budget.settle(actual_cost)
        return results

    # -- admission -------------------------------------------------------

    def _admit(self, spawn: ResolvedSpawn, outcome: RunOutcome) -> PerspectiveResult:
        """Runtime status gates admission before any parsing is attempted.

        A perspective that claims success in its prose but timed out at the
        runtime level must not reach the convergence gate as a live dossier.
        """
        if outcome.status is not RunStatus.COMPLETED:
            self._telemetry.emit(
                "storm.run.not_completed",
                perspective_id=spawn.intent.perspective_id,
                run_id=outcome.run_id,
                status=str(outcome.status),
            )
            return PerspectiveResult(
                intent=spawn.intent,
                outcome=outcome,
                quarantine_reason=f"runtime status {outcome.status}",
            )

        try:
            dossier = parse_dossier(
                outcome.result_text,
                perspective_id=spawn.intent.perspective_id,
                round_index=spawn.intent.round_index,
            )
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            self._telemetry.emit(
                "storm.dossier.unparseable",
                perspective_id=spawn.intent.perspective_id,
                run_id=outcome.run_id,
                error=str(exc),
            )
            return PerspectiveResult(
                intent=spawn.intent,
                outcome=outcome,
                quarantine_reason=f"unparseable dossier: {exc}",
            )

        self._telemetry.emit(
            "storm.dossier.admitted",
            perspective_id=spawn.intent.perspective_id,
            run_id=outcome.run_id,
            claims=len(dossier.claims),
            cost_usd=outcome.cost_usd,
        )
        return PerspectiveResult(
            intent=spawn.intent, outcome=outcome, dossier=dossier, admitted=True
        )


def _quarantine(
    intent: PerspectiveIntent,
    status: RunStatus,
    reason: str,
    *,
    run_id: str = "",
) -> PerspectiveResult:
    return PerspectiveResult(
        intent=intent,
        outcome=RunOutcome(run_id=run_id, status=status),
        quarantine_reason=reason,
    )


def _chunk(items: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


# --------------------------------------------------------------------------
# Dossier parsing
# --------------------------------------------------------------------------


def parse_dossier(raw: str, *, perspective_id: str, round_index: int) -> Dossier:
    """Strict parse. Anything ambiguous is a parse failure, not a repair job."""
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("dossier payload must be a JSON object")

    raw_claims = payload.get("claims", [])
    if not isinstance(raw_claims, list):
        raise ValueError("claims must be a list")

    claims: list[Claim] = []
    for index, item in enumerate(raw_claims):
        if not isinstance(item, dict):
            raise ValueError(f"claim {index} must be an object")
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"claim {index} missing non-empty text")
        claims.append(
            Claim(
                claim_id=str(item.get("id") or f"{perspective_id}:{round_index}:{index}"),
                text=text.strip(),
                source_url=item.get("source_url"),
                confidence=float(item.get("confidence", 0.5)),
            )
        )

    questions = payload.get("open_questions", [])
    if not isinstance(questions, list):
        raise ValueError("open_questions must be a list")

    return Dossier(
        perspective_id=perspective_id,
        round_index=round_index,
        claims=tuple(claims),
        open_questions=tuple(str(q) for q in questions),
    )


# --------------------------------------------------------------------------
# Convergence gate (LangGraph-side, not OpenClaw-side)
# --------------------------------------------------------------------------


class GateDecision(StrEnum):
    CONVERGED = "converged"
    CONTINUE = "continue"
    ABORT = "abort"


@dataclass(frozen=True, slots=True)
class GatePolicy:
    min_admitted: int = 3
    max_rounds: int = 4
    novelty_floor: float = 0.15
    require_questions_closed: bool = False


@dataclass(frozen=True, slots=True)
class ConvergenceReport:
    decision: GateDecision
    round_index: int
    admitted: int
    quarantined: int
    novelty: float
    open_questions: int
    reasons: tuple[str, ...] = ()


def evaluate_convergence(
    results: Sequence[PerspectiveResult],
    *,
    seen_claims: set[str],
    round_index: int,
    policy: GatePolicy | None = None,
) -> ConvergenceReport:
    """Decide whether to run another round.

    Quorum is checked before novelty. A round where most perspectives were
    quarantined can look artificially "converged" -- few new claims arrive
    precisely because nobody reported. That failure mode is why quorum blocks
    CONVERGED outright rather than merely lowering confidence.
    """
    policy = policy or GatePolicy()
    admitted = [r for r in results if r.admitted and r.dossier is not None]
    quarantined = len(results) - len(admitted)
    reasons: list[str] = []

    round_claims = [c for r in admitted for c in r.dossier.claims if r.dossier is not None]
    fresh = [c for c in round_claims if _fingerprint(c) not in seen_claims]
    novelty = (len(fresh) / len(round_claims)) if round_claims else 0.0
    open_questions = sum(
        len(r.dossier.open_questions) for r in admitted if r.dossier is not None
    )

    if len(admitted) < policy.min_admitted:
        reasons.append(
            f"quorum unmet: {len(admitted)}/{policy.min_admitted} admitted "
            f"({quarantined} quarantined)"
        )
        decision = (
            GateDecision.CONTINUE
            if round_index + 1 < policy.max_rounds
            else GateDecision.ABORT
        )
        return ConvergenceReport(
            decision=decision,
            round_index=round_index,
            admitted=len(admitted),
            quarantined=quarantined,
            novelty=novelty,
            open_questions=open_questions,
            reasons=tuple(reasons),
        )

    if round_index + 1 >= policy.max_rounds:
        reasons.append(f"round ceiling {policy.max_rounds} reached")
        decision = GateDecision.CONVERGED
    elif novelty < policy.novelty_floor:
        reasons.append(f"novelty {novelty:.2f} below floor {policy.novelty_floor:.2f}")
        decision = GateDecision.CONVERGED
    elif policy.require_questions_closed and open_questions == 0:
        reasons.append("all open questions closed")
        decision = GateDecision.CONVERGED
    else:
        reasons.append(f"novelty {novelty:.2f} still above floor")
        decision = GateDecision.CONTINUE

    return ConvergenceReport(
        decision=decision,
        round_index=round_index,
        admitted=len(admitted),
        quarantined=quarantined,
        novelty=novelty,
        open_questions=open_questions,
        reasons=tuple(reasons),
    )


def _fingerprint(claim: Claim) -> str:
    return " ".join(claim.text.lower().split())


# --------------------------------------------------------------------------
# LangGraph nodes (framework-free so they stay unit-testable)
# --------------------------------------------------------------------------


class StormState(TypedDict, total=False):
    topic: str
    round_index: int
    intents: list[PerspectiveIntent]
    results: list[PerspectiveResult]
    dossiers: list[Dossier]
    seen_claims: set[str]
    report: ConvergenceReport
    decision: str


def make_fanout_node(
    rail: OpenClawPerspectiveRail, *, dry_run: bool | None = None
) -> Callable[[StormState], StormState]:
    def fanout_node(state: StormState) -> StormState:
        intents = state.get("intents", [])
        results = rail.fan_out(intents, dry_run=dry_run)
        dossiers = [r.dossier for r in results if r.admitted and r.dossier is not None]
        return {
            **state,
            "results": results,
            "dossiers": [*state.get("dossiers", []), *dossiers],
        }

    return fanout_node


def make_gate_node(
    policy: GatePolicy | None = None,
) -> Callable[[StormState], StormState]:
    def gate_node(state: StormState) -> StormState:
        seen = set(state.get("seen_claims", set()))
        round_index = state.get("round_index", 0)
        results = state.get("results", [])

        report = evaluate_convergence(
            results, seen_claims=seen, round_index=round_index, policy=policy
        )
        for result in results:
            if result.admitted and result.dossier is not None:
                seen.update(_fingerprint(c) for c in result.dossier.claims)

        return {
            **state,
            "report": report,
            "decision": str(report.decision),
            "seen_claims": seen,
            "round_index": round_index + 1,
        }

    return gate_node


def route_on_decision(state: StormState) -> str:
    return state.get("decision", GateDecision.ABORT.value)
