from agent_os.policy.base import Decision, PolicyRequest, RiskLevel, SideEffectClass
from agent_os.policy.engine import InProcessPolicyEngine, PolicyConfig, ToolRule


def _req(**kw):
    base = {"tenant": "t", "actor": "a", "graph": "g"}
    base.update(kw)
    return PolicyRequest(**base)


async def test_read_only_allowed_by_default():
    engine = InProcessPolicyEngine()
    res = await engine.evaluate(
        _req(requested_tool="knowledge_lookup", side_effect_class=SideEffectClass.READ_ONLY)
    )
    assert res.decision == Decision.ALLOW


async def test_irreversible_default_deny():
    engine = InProcessPolicyEngine()
    res = await engine.evaluate(
        _req(
            requested_tool="danger",
            side_effect_class=SideEffectClass.IRREVERSIBLE_WRITE,
            risk_level=RiskLevel.HIGH,
        )
    )
    assert res.decision == Decision.DENY
    assert res.reason_code == "default_deny_side_effect"


async def test_external_execution_requires_approval_with_rule():
    cfg = PolicyConfig(
        tool_rules={"sim": ToolRule(tool="sim", require_approval_at_or_above=RiskLevel.HIGH)}
    )
    engine = InProcessPolicyEngine(cfg)
    res = await engine.evaluate(
        _req(
            requested_tool="sim",
            side_effect_class=SideEffectClass.EXTERNAL_EXECUTION,
            risk_level=RiskLevel.HIGH,
        )
    )
    assert res.decision == Decision.REQUIRE_APPROVAL
    assert res.reason_code == "approval_required_by_risk"


async def test_explicit_deny():
    cfg = PolicyConfig(tool_rules={"x": ToolRule(tool="x", decision=Decision.DENY)})
    engine = InProcessPolicyEngine(cfg)
    res = await engine.evaluate(
        _req(requested_tool="x", side_effect_class=SideEffectClass.REVERSIBLE_WRITE)
    )
    assert res.decision == Decision.DENY


async def test_constrained_execution():
    cfg = PolicyConfig(
        tool_rules={
            "y": ToolRule(
                tool="y", require_approval_at_or_above=None, constraints={"max_rows": 100}
            )
        }
    )
    engine = InProcessPolicyEngine(cfg)
    res = await engine.evaluate(
        _req(
            requested_tool="y",
            side_effect_class=SideEffectClass.REVERSIBLE_WRITE,
            risk_level=RiskLevel.MEDIUM,
        )
    )
    assert res.decision == Decision.ALLOW
    assert res.constraints == {"max_rows": 100}


async def test_budget_exhaustion_denies():
    engine = InProcessPolicyEngine()
    res = await engine.evaluate(
        _req(requested_tool="knowledge_lookup", remaining_budget={"hard_exhausted": True})
    )
    assert res.decision == Decision.DENY
    assert res.reason_code == "budget_exhausted"


async def test_model_allowlist_denies_unlisted():
    cfg = PolicyConfig(model_allowlist=["gpt-allowed"])
    engine = InProcessPolicyEngine(cfg)
    res = await engine.evaluate(_req(requested_model="gpt-forbidden"))
    assert res.decision == Decision.DENY
    assert res.reason_code == "model_not_allowlisted"
