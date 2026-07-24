"""In-process default-deny policy engine and its rule model."""

from __future__ import annotations

from pydantic import BaseModel, Field

from agent_os.policy.base import (
    Decision,
    PolicyEngine,
    PolicyRequest,
    PolicyResult,
    RiskLevel,
    SideEffectClass,
)


class ToolRule(BaseModel):
    """Explicit permission for a tool. Absence ⇒ default-deny for side effects."""

    tool: str
    decision: Decision = Decision.ALLOW
    require_approval_at_or_above: RiskLevel | None = RiskLevel.HIGH
    max_risk: RiskLevel = RiskLevel.CRITICAL
    constraints: dict = Field(default_factory=dict)


class PolicyConfig(BaseModel):
    version: str = "1"
    # Side-effect classes that are allowed by default (within budget).
    default_allow_side_effects: list[SideEffectClass] = Field(
        default_factory=lambda: [SideEffectClass.READ_ONLY, SideEffectClass.REVERSIBLE_WRITE]
    )
    tool_rules: dict[str, ToolRule] = Field(default_factory=dict)
    model_allowlist: list[str] = Field(default_factory=list)
    # Data classifications forbidden from leaving the process (require local providers).
    restricted_data_classes: list[str] = Field(default_factory=lambda: ["restricted"])


_RISK_ORDER = {
    RiskLevel.LOW: 0,
    RiskLevel.MEDIUM: 1,
    RiskLevel.HIGH: 2,
    RiskLevel.CRITICAL: 3,
}


class InProcessPolicyEngine(PolicyEngine):
    """Deterministic rule engine. Default-deny for irreversible/external effects."""

    def __init__(self, config: PolicyConfig | None = None) -> None:
        self.config = config or PolicyConfig()
        self.version = self.config.version

    async def evaluate(self, request: PolicyRequest) -> PolicyResult:
        v = self.config.version

        # Model allowlist check.
        if (
            request.requested_model
            and self.config.model_allowlist
            and request.requested_model not in self.config.model_allowlist
        ):
            return PolicyResult(
                decision=Decision.DENY,
                reason_code="model_not_allowlisted",
                explanation=f"Model {request.requested_model} not permitted for this tenant.",
                policy_version=v,
            )

        # Budget guard surfaced as policy (kernel also enforces separately).
        rb = request.remaining_budget
        if rb.get("hard_exhausted"):
            return PolicyResult(
                decision=Decision.DENY,
                reason_code="budget_exhausted",
                explanation="Run budget is exhausted; no further governed actions permitted.",
                policy_version=v,
            )

        # No tool requested ⇒ evaluate node/model action (allow within budget).
        if request.requested_tool is None:
            return PolicyResult(
                decision=Decision.ALLOW,
                reason_code="node_action_allowed",
                explanation="Non-tool action permitted within budget.",
                policy_version=v,
            )

        rule = self.config.tool_rules.get(request.requested_tool)
        sec = request.side_effect_class

        # Default-deny: irreversible/external need an explicit allow rule.
        needs_explicit = sec in (
            SideEffectClass.IRREVERSIBLE_WRITE,
            SideEffectClass.EXTERNAL_EXECUTION,
        )
        if needs_explicit and rule is None:
            return PolicyResult(
                decision=Decision.DENY,
                reason_code="default_deny_side_effect",
                explanation=(
                    f"Tool '{request.requested_tool}' has side-effect class "
                    f"'{sec.value}' which is denied by default. Add an explicit policy rule."
                ),
                policy_version=v,
            )

        # If no rule but side effect is in the default-allow set → allow.
        if rule is None:
            if sec in self.config.default_allow_side_effects:
                return PolicyResult(
                    decision=Decision.ALLOW,
                    reason_code="default_allow_low_risk",
                    explanation=f"'{sec.value}' permitted by default within budget.",
                    policy_version=v,
                )
            return PolicyResult(
                decision=Decision.DENY,
                reason_code="no_matching_rule",
                explanation="No policy rule permits this action.",
                policy_version=v,
            )

        # Rule exists — honour explicit deny.
        if rule.decision == Decision.DENY:
            return PolicyResult(
                decision=Decision.DENY,
                reason_code="explicit_deny",
                explanation=f"Tool '{rule.tool}' is explicitly denied.",
                policy_version=v,
            )

        # Risk ceiling.
        if _RISK_ORDER[request.risk_level] > _RISK_ORDER[rule.max_risk]:
            return PolicyResult(
                decision=Decision.DENY,
                reason_code="risk_exceeds_max",
                explanation=(
                    f"Risk '{request.risk_level.value}' exceeds allowed max "
                    f"'{rule.max_risk.value}'."
                ),
                policy_version=v,
            )

        # Approval threshold.
        threshold = rule.require_approval_at_or_above
        if threshold is not None and _RISK_ORDER[request.risk_level] >= _RISK_ORDER[threshold]:
            return PolicyResult(
                decision=Decision.REQUIRE_APPROVAL,
                reason_code="approval_required_by_risk",
                explanation=(
                    f"Risk '{request.risk_level.value}' requires human approval "
                    f"(threshold '{threshold.value}')."
                ),
                constraints=rule.constraints,
                policy_version=v,
            )

        return PolicyResult(
            decision=Decision.ALLOW,
            reason_code="rule_allowed",
            explanation=f"Tool '{rule.tool}' permitted by policy rule.",
            constraints=rule.constraints,
            policy_version=v,
        )
