# Reference OPA policy mirroring the in-process default-deny engine.
# Decision endpoint: data.agentos.authz
package agentos.authz

import future.keywords.if
import future.keywords.in

default decision := "deny"
default reason_code := "default_deny"
default explanation := "Denied by default."
default policy_version := "opa-1"

allowed_side_effects := {"read_only", "reversible_write"}
approval_tools := {"simulated_operation"}

# Budget exhausted → deny.
decision := "deny" if { input.remaining_budget.hard_exhausted }

# Read-only / reversible writes are allowed within budget.
decision := "allow" if {
    not input.remaining_budget.hard_exhausted
    input.side_effect_class in allowed_side_effects
}

# Explicitly-permitted high-risk tools require approval.
decision := "require_approval" if {
    not input.remaining_budget.hard_exhausted
    input.requested_tool in approval_tools
    input.risk_level in {"high", "critical"}
}

reason_code := "budget_exhausted" if { input.remaining_budget.hard_exhausted }
reason_code := "default_allow_low_risk" if {
    not input.remaining_budget.hard_exhausted
    input.side_effect_class in allowed_side_effects
}
reason_code := "approval_required_by_risk" if {
    input.requested_tool in approval_tools
    input.risk_level in {"high", "critical"}
}
