"""External provider adapters (OpenAI, Ollama, vLLM).

OPTIONAL ADAPTERS — not usable without external infrastructure/keys. They are
disabled by default and never on the default execution path. Each performs real
HTTP via httpx (or the OpenAI SDK) but is only constructed when explicitly
enabled in config. Contract tests exercise them through a mocked transport.
"""

from __future__ import annotations

from typing import Any

import httpx

from agent_os.models.base import (
    Capability,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    Usage,
)
from agent_os.observability.clock import utcnow


class _HTTPProvider(ModelProvider):
    """Shared plumbing for OpenAI-compatible HTTP chat endpoints."""

    name = "http"

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        default_model: str = "default",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.default_model = default_model
        self._transport = transport  # inject a MockTransport in contract tests

    def capabilities(self) -> set[Capability]:
        return {Capability.TEXT, Capability.CHAT, Capability.JSON}

    def models(self) -> list[str]:
        return [self.default_model]

    def estimate_cost(self, request: ModelRequest) -> float:
        return round(0.000002 * max(1, request.max_tokens), 8)

    def _client(self) -> httpx.AsyncClient:
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return httpx.AsyncClient(
            base_url=self.base_url, headers=headers, transport=self._transport, timeout=30.0
        )

    async def available(self) -> bool:
        try:
            async with self._client() as client:
                resp = await client.get("/models")
                return resp.status_code < 500
        except Exception:
            return False

    async def generate(self, request: ModelRequest, model: str) -> ModelResponse:
        started = utcnow()
        payload: dict[str, Any] = {
            "model": model or self.default_model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages]
            or [{"role": "user", "content": request.as_prompt()}],
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        async with self._client() as client:
            resp = await client.post("/chat/completions", json=payload)
            resp.raise_for_status()
            data = resp.json()
        text = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        latency_ms = (utcnow() - started).total_seconds() * 1000
        return ModelResponse(
            request_id=request.request_id,
            provider=self.name,
            model=model or self.default_model,
            text=text,
            usage=Usage(
                prompt_tokens=usage.get("prompt_tokens", 0),
                completion_tokens=usage.get("completion_tokens", 0),
            ),
            latency_ms=latency_ms,
            estimated_cost_usd=self.estimate_cost(request),
        )


class OpenAIProvider(_HTTPProvider):
    name = "openai"

    def __init__(self, api_key: str, base_url: str | None = None, **kw: Any) -> None:
        super().__init__(base_url or "https://api.openai.com/v1", api_key, "gpt-4o-mini", **kw)


class OllamaProvider(_HTTPProvider):
    name = "ollama"

    def __init__(self, base_url: str, **kw: Any) -> None:
        # Ollama exposes an OpenAI-compatible endpoint at /v1.
        super().__init__(base_url.rstrip("/") + "/v1", None, "llama3", **kw)


class VLLMProvider(_HTTPProvider):
    name = "vllm"

    def __init__(self, base_url: str, **kw: Any) -> None:
        super().__init__(base_url, None, "vllm-model", **kw)
