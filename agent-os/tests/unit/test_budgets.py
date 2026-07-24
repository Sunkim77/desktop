from agent_os.budgets.governor import (
    ActionKind,
    BudgetGovernor,
    BudgetLimits,
    BudgetOutcome,
    BudgetState,
    BudgetUsage,
)


def test_ok_within_budget():
    gov = BudgetGovernor()
    state = BudgetState(limits=BudgetLimits(max_cost_usd=1.0))
    check = gov.check(state, ActionKind.MODEL_CALL, est_cost_usd=0.01)
    assert check.outcome == BudgetOutcome.OK


def test_hard_exhaustion_on_count():
    gov = BudgetGovernor()
    state = BudgetState(limits=BudgetLimits(max_model_calls=1), usage=BudgetUsage(model_calls=1))
    check = gov.check(state, ActionKind.MODEL_CALL)
    assert check.outcome == BudgetOutcome.HARD_EXHAUSTED


def test_verification_reserve_blocks_normal_but_allows_verification():
    gov = BudgetGovernor()
    limits = BudgetLimits(max_cost_usd=1.0, verification_reserve_fraction=0.2)
    state = BudgetState(limits=limits, usage=BudgetUsage(cost_usd=0.85))
    normal = gov.check(state, ActionKind.MODEL_CALL, est_cost_usd=0.05)
    assert normal.suggest_cheaper_model or normal.outcome != BudgetOutcome.OK
    verif = gov.check(state, ActionKind.MODEL_CALL, est_cost_usd=0.05, is_verification=True)
    assert verif.outcome in (BudgetOutcome.OK, BudgetOutcome.SOFT_WARNING)


def test_soft_warning_near_limit():
    gov = BudgetGovernor()
    state = BudgetState(
        limits=BudgetLimits(max_cost_usd=1.0, soft_warning_fraction=0.8),
        usage=BudgetUsage(cost_usd=0.7),
    )
    check = gov.check(state, ActionKind.MODEL_CALL, est_cost_usd=0.11)
    assert check.outcome == BudgetOutcome.SOFT_WARNING


def test_accounting_accumulates():
    gov = BudgetGovernor()
    state = BudgetState(limits=BudgetLimits())
    state = gov.account(state, ActionKind.MODEL_CALL, tokens=100, cost_usd=0.01)
    state = gov.account(state, ActionKind.TOOL_CALL)
    assert state.usage.model_calls == 1
    assert state.usage.tool_calls == 1
    assert state.usage.tokens == 100
    assert abs(state.usage.cost_usd - 0.01) < 1e-9


def test_projected_cost_over_hard_limit():
    gov = BudgetGovernor()
    state = BudgetState(limits=BudgetLimits(max_cost_usd=0.1))
    check = gov.check(state, ActionKind.MODEL_CALL, est_cost_usd=0.5)
    assert check.outcome == BudgetOutcome.HARD_EXHAUSTED
