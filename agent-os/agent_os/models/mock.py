"""Deterministic mock provider — the default everywhere (tests, local smoke).

Given the same request it always returns the same output, with no network access.
It understands a small set of task hints (via request.metadata['task']) so domain
graphs can drive it deterministically, and it produces stable pseudo-embeddings.
"""

from __future__ import annotations

import hashlib
import json
import math

from agent_os.models.base import (
    Capability,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    Usage,
)


def _hash_floats(text: str, dim: int = 64) -> list[float]:
    """Stable, deterministic unit-norm pseudo-embedding derived from the text."""
    vals: list[float] = []
    counter = 0
    while len(vals) < dim:
        h = hashlib.sha256(f"{text}:{counter}".encode()).digest()
        for i in range(0, len(h), 4):
            if len(vals) >= dim:
                break
            n = int.from_bytes(h[i : i + 4], "big")
            vals.append((n / 2**32) * 2 - 1)
        counter += 1
    norm = math.sqrt(sum(v * v for v in vals)) or 1.0
    return [v / norm for v in vals]


class MockProvider(ModelProvider):
    name = "mock"

    def capabilities(self) -> set[Capability]:
        return {
            Capability.TEXT,
            Capability.CHAT,
            Capability.JSON,
            Capability.EMBEDDING,
            Capability.REASONING,
            Capability.LONG_CONTEXT,
        }

    async def available(self) -> bool:
        return True

    def models(self) -> list[str]:
        return ["mock-small", "mock-large", "mock-embed"]

    def estimate_cost(self, request: ModelRequest) -> float:
        # Free, but return a tiny deterministic nonzero cost for accounting tests.
        return round(0.000001 * max(1, request.max_tokens), 8)

    async def generate(self, request: ModelRequest, model: str) -> ModelResponse:
        prompt = request.as_prompt()
        if Capability.EMBEDDING in request.required_capabilities or model == "mock-embed":
            emb = _hash_floats(prompt)
            return ModelResponse(
                request_id=request.request_id,
                provider=self.name,
                model=model,
                embedding=emb,
                usage=Usage(prompt_tokens=len(prompt.split()), completion_tokens=0),
                estimated_cost_usd=self.estimate_cost(request),
                latency_ms=1.0,
            )

        text = self._respond(request)
        completion_tokens = len(text.split())
        return ModelResponse(
            request_id=request.request_id,
            provider=self.name,
            model=model,
            text=text,
            usage=Usage(prompt_tokens=len(prompt.split()), completion_tokens=completion_tokens),
            estimated_cost_usd=self.estimate_cost(request),
            latency_ms=1.0,
            raw_metadata={"deterministic": True},
        )

    def _respond(self, request: ModelRequest) -> str:
        """Deterministic, task-aware responses. Domain graphs pass a 'task' hint."""
        task = request.metadata.get("task")
        ctx = request.metadata.get("context", {})
        if task == "plan":
            question = ctx.get("question", request.as_prompt())
            return json.dumps(
                {
                    "plan": [
                        "Identify key sub-questions",
                        "Gather evidence from the knowledge base",
                        "Verify evidence and detect contradictions",
                        "Synthesize a grounded answer",
                    ],
                    "rationale": f"Structured investigation of: {question[:120]}",
                }
            )
        if task == "perspectives":
            return json.dumps({"perspectives": ["technical", "operational", "risk", "cost"]})
        if task == "questions":
            return json.dumps(
                {
                    "questions": [
                        "What is the core mechanism?",
                        "What are the known limitations?",
                        "What evidence supports the main claim?",
                    ]
                }
            )
        if task == "synthesize":
            findings = ctx.get("findings", [])
            summary = "; ".join(str(f.get("claim", "")) for f in findings[:3])
            return json.dumps(
                {
                    "executive_summary": f"Synthesis grounded in {len(findings)} evidence items.",
                    "detail": summary or "No findings available.",
                }
            )
        if task == "critique":
            return json.dumps(
                {"issues": [], "confidence": 0.82, "notes": "Claims are evidence-linked."}
            )
        # Generic deterministic echo-style answer.
        digest = hashlib.sha256(request.as_prompt().encode()).hexdigest()[:8]
        return f"[mock:{digest}] {request.as_prompt()[:200]}"
