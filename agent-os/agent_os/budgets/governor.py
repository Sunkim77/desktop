"""Budget governor. Pre-check before an action; account after it. Budget state
lives in ``Run.budget`` and is persisted under optimistic concurrency by the
kernel, so accounting is safe under concurrent updates.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class BudgetOutcome(str, Enum):
    OK = "ok"
    SOFT_WARNING = "soft_warning"
    HARD_EXHAUSTED = "hard_exhausted"


class BudgetLimits(BaseModel):
    max_model_calls: int = 50
    max_tool_calls: int = 50
    max_tokens: int = 100_000
    max_cost_usd: float = 1.0
    max_elapsed_seconds: float = 300.0
    max_retries: int = 8
    max_steps: int = 100
    max_artifacts: int = 50
    max_external_writes: int = 10
    # Fraction of budget reserved for verification (kernel refuses to spend below this).
    verification_reserve_fraction: float = 0.15
    soft_warning_fraction: float = 0.8


class BudgetUsage(BaseModel):
    model_calls: int = 0
    tool_calls: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    elapsed_seconds: float = 0.0
    retries: int = 0
    steps: int = 0
    artifacts: int = 0
    external_writes: int = 0


class BudgetState(BaseModel):
    limits: BudgetLimits = Field(default_factory=BudgetLimits)
    usage: BudgetUsage = Field(default_factory=BudgetUsage)

    @property
    def hard_exhausted(self) -> bool:
        u, lim = self.usage, self.limits
        return (
            u.model_calls >= lim.max_model_calls
            or u.tool_calls >= lim.max_tool_calls
            or u.tokens >= lim.max_tokens
            or u.cost_usd >= lim.max_cost_usd
            or u.retries >= lim.max_retries
            or u.steps >= lim.max_steps
            or u.artifacts >= lim.max_artifacts
            or u.external_writes >= lim.max_external_writes
        )


class BudgetCheck(BaseModel):
    outcome: BudgetOutcome
    reason: str = ""
    remaining_cost_usd: float = 0.0
    remaining_tokens: int = 0
    suggest_cheaper_model: bool = False


# Cost each action *class* is expected to consume (used for reserve math).
class ActionKind(str, Enum):
    MODEL_CALL = "model_call"
    TOOL_CALL = "tool_call"
    STEP = "step"
    ARTIFACT = "artifact"
    EXTERNAL_WRITE = "external_write"
    RETRY = "retry"


class BudgetGovernor:
    """Pure functions over ``BudgetState``. The kernel persists the state."""

    def check(
        self,
        state: BudgetState,
        kind: ActionKind,
        *,
        est_tokens: int = 0,
        est_cost_usd: float = 0.0,
        is_verification: bool = False,
    ) -> BudgetCheck:
        """Pre-action check. Reserves budget for verification for non-verification
        actions so the verifier can always run."""
        u, lim = state.usage, state.limits
        reserve = 0.0 if is_verification else lim.max_cost_usd * lim.verification_reserve_fraction
        remaining_cost = lim.max_cost_usd - u.cost_usd
        remaining_tokens = lim.max_tokens - u.tokens

        if state.hard_exhausted:
            return BudgetCheck(
                outcome=BudgetOutcome.HARD_EXHAUSTED,
                reason="budget already exhausted",
                remaining_cost_usd=remaining_cost,
                remaining_tokens=remaining_tokens,
            )

        # Count-based ceilings per kind.
        count_map = {
            ActionKind.MODEL_CALL: (u.model_calls, lim.max_model_calls),
            ActionKind.TOOL_CALL: (u.tool_calls, lim.max_tool_calls),
            ActionKind.STEP: (u.steps, lim.max_steps),
            ActionKind.ARTIFACT: (u.artifacts, lim.max_artifacts),
            ActionKind.EXTERNAL_WRITE: (u.external_writes, lim.max_external_writes),
            ActionKind.RETRY: (u.retries, lim.max_retries),
        }
        cur, cap = count_map[kind]
        if cur + 1 > cap:
            return BudgetCheck(
                outcome=BudgetOutcome.HARD_EXHAUSTED,
                reason=f"{kind.value} count limit reached ({cap})",
                remaining_cost_usd=remaining_cost,
                remaining_tokens=remaining_tokens,
            )

        projected_cost = u.cost_usd + est_cost_usd
        if projected_cost > lim.max_cost_usd - reserve:
            # Over the reserved line — suggest a cheaper model before hard-failing.
            if projected_cost > lim.max_cost_usd:
                return BudgetCheck(
                    outcome=BudgetOutcome.HARD_EXHAUSTED,
                    reason="projected cost exceeds hard cost limit",
                    remaining_cost_usd=remaining_cost,
                    remaining_tokens=remaining_tokens,
                )
            return BudgetCheck(
                outcome=BudgetOutcome.SOFT_WARNING,
                reason="within verification reserve; use cheaper model",
                remaining_cost_usd=remaining_cost,
                remaining_tokens=remaining_tokens,
                suggest_cheaper_model=True,
            )

        if u.tokens + est_tokens > lim.max_tokens:
            return BudgetCheck(
                outcome=BudgetOutcome.HARD_EXHAUSTED,
                reason="projected tokens exceed limit",
                remaining_cost_usd=remaining_cost,
                remaining_tokens=remaining_tokens,
            )

        # Soft warning threshold on cost.
        if projected_cost >= lim.max_cost_usd * lim.soft_warning_fraction:
            return BudgetCheck(
                outcome=BudgetOutcome.SOFT_WARNING,
                reason="approaching cost limit",
                remaining_cost_usd=remaining_cost,
                remaining_tokens=remaining_tokens,
            )
        return BudgetCheck(
            outcome=BudgetOutcome.OK,
            remaining_cost_usd=remaining_cost,
            remaining_tokens=remaining_tokens,
        )

    def account(
        self,
        state: BudgetState,
        kind: ActionKind,
        *,
        tokens: int = 0,
        cost_usd: float = 0.0,
        elapsed_seconds: float = 0.0,
    ) -> BudgetState:
        """Post-action accounting. Returns a new state (caller persists it)."""
        u = state.usage.model_copy()
        u.tokens += tokens
        u.cost_usd = round(u.cost_usd + cost_usd, 8)
        u.elapsed_seconds += elapsed_seconds
        if kind == ActionKind.MODEL_CALL:
            u.model_calls += 1
        elif kind == ActionKind.TOOL_CALL:
            u.tool_calls += 1
        elif kind == ActionKind.STEP:
            u.steps += 1
        elif kind == ActionKind.ARTIFACT:
            u.artifacts += 1
        elif kind == ActionKind.EXTERNAL_WRITE:
            u.external_writes += 1
        elif kind == ActionKind.RETRY:
            u.retries += 1
        return state.model_copy(update={"usage": u})
