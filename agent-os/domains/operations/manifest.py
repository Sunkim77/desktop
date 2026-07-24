"""Operations domain manifest, graph factory, and its policy requirements."""

from __future__ import annotations

from agent_os.graphs.contract import DomainManifest, GraphSpec
from agent_os.policy.base import Decision, RiskLevel
from agent_os.policy.engine import PolicyConfig, ToolRule

from domains.operations.models import OperationsInput, OperationsResult
from domains.operations.nodes import NODES

# The simulated external operation is default-deny; the domain explicitly permits
# it, but requires human approval at HIGH risk. The graph's approval gate enforces
# the human sign-off; the tool rule authorizes execution once approved.
POLICY = PolicyConfig(
    version="ops-1",
    tool_rules={
        "simulated_operation": ToolRule(
            tool="simulated_operation",
            decision=Decision.ALLOW,
            require_approval_at_or_above=RiskLevel.HIGH,
            max_risk=RiskLevel.CRITICAL,
        )
    },
)


def factory() -> GraphSpec:
    return GraphSpec(name="operations", version="1.0.0", entry="intake", nodes=NODES)


MANIFEST = DomainManifest(
    name="operations",
    version="1.0.0",
    summary="Governed side-effect graph: policy, approval gate, idempotent execution.",
    input_model=OperationsInput,
    output_model=OperationsResult,
    factory=factory,
    policy_config=POLICY,
    required_permissions=["ops:execute"],
    tools=["simulated_operation"],
    eval_cases=["requires_approval", "idempotent_replay"],
)
