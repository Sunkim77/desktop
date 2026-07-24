"""OPA (Open Policy Agent) adapter.

OPTIONAL ADAPTER — requires a running OPA server. Disabled unless a base URL is
provided. It POSTs the policy input to a decision endpoint and maps the response
to a ``PolicyResult``. Contract tests exercise it via a mocked transport.
"""

from __future__ import annotations

import httpx

from agent_os.policy.base import Decision, PolicyEngine, PolicyRequest, PolicyResult


class OPAPolicyEngine(PolicyEngine):
    def __init__(
        self,
        base_url: str,
        decision_path: str = "agentos/authz",
        transport: httpx.AsyncBaseTransport | None = None,
        version: str = "opa-1",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.decision_path = decision_path.strip("/")
        self._transport = transport
        self.version = version

    async def evaluate(self, request: PolicyRequest) -> PolicyResult:
        url = f"/v1/data/{self.decision_path}"
        async with httpx.AsyncClient(
            base_url=self.base_url, transport=self._transport, timeout=10.0
        ) as client:
            resp = await client.post(url, json={"input": request.model_dump(mode="json")})
            resp.raise_for_status()
            result = resp.json().get("result", {})
        decision = Decision(result.get("decision", "deny"))
        return PolicyResult(
            decision=decision,
            reason_code=result.get("reason_code", "opa_decision"),
            explanation=result.get("explanation", "Decision from OPA."),
            constraints=result.get("constraints", {}),
            policy_version=result.get("policy_version", self.version),
        )
