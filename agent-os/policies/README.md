# Policies

AgentOS ships two policy backends (see ADR-0005):

- **In-process** (`agent_os.policy.engine.InProcessPolicyEngine`) — the default.
  Rules come from each domain's `MANIFEST.policy_config` and the base config.
  `default-deny` applies to `irreversible_write` and `external_execution`.
- **OPA adapter** (`agent_os.policy.opa.OPAPolicyEngine`) — optional; requires a
  running OPA server. `agentos.rego` is a reference policy that mirrors the
  in-process defaults so you can lift-and-shift.

`default.yaml` documents the effective default configuration (informational; the
authoritative defaults live in code so they are type-checked and tested).
