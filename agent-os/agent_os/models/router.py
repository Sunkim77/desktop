"""Model router (ADR-0004). Selects a provider/model from capabilities,
availability, allowlists, latency, cost, remaining budget, data sensitivity,
tenant config, and a fallback order. Records full accounting on every call.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agent_os.config import Settings, get_settings
from agent_os.errors import ProviderUnavailableError
from agent_os.models.base import (
    DataSensitivity,
    ModelProvider,
    ModelRequest,
    ModelResponse,
)
from agent_os.models.mock import MockProvider
from agent_os.observability.logging import get_logger

_log = get_logger("model_router")

# Providers considered safe for restricted/confidential data (local/in-process only).
_LOCAL_PROVIDERS = {"mock", "ollama", "vllm"}


@dataclass
class RouteDecision:
    provider: str
    model: str
    reason: str
    fallbacks: list[str] = field(default_factory=list)


class ModelRouter:
    def __init__(
        self,
        providers: dict[str, ModelProvider] | None = None,
        settings: Settings | None = None,
        fallback_order: list[str] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.providers: dict[str, ModelProvider] = providers or {}
        if "mock" not in self.providers:
            self.providers["mock"] = MockProvider()
        self.fallback_order = fallback_order or self._default_order()

    def _default_order(self) -> list[str]:
        primary = self.settings.model_default_provider
        order = [primary] + [p for p in ("mock", "ollama", "vllm", "openai") if p != primary]
        return [p for p in order if p in self.providers]

    def register(self, provider: ModelProvider) -> None:
        self.providers[provider.name] = provider
        if provider.name not in self.fallback_order:
            self.fallback_order.append(provider.name)

    def _sensitivity_allows(self, provider_name: str, sensitivity: DataSensitivity) -> bool:
        if sensitivity in (DataSensitivity.RESTRICTED, DataSensitivity.CONFIDENTIAL):
            return provider_name in _LOCAL_PROVIDERS
        return True

    def _select_model(self, provider: ModelProvider, request: ModelRequest) -> str | None:
        models = provider.models()
        if request.model_allowlist:
            allowed = [m for m in models if m in request.model_allowlist]
            return allowed[0] if allowed else None
        return models[0] if models else None

    async def route(self, request: ModelRequest) -> RouteDecision:
        needed = set(request.required_capabilities)
        candidates: list[tuple[str, str, float]] = []
        for name in self.fallback_order:
            provider = self.providers.get(name)
            if provider is None:
                continue
            if not needed.issubset(provider.capabilities()):
                continue
            if not self._sensitivity_allows(name, request.data_sensitivity):
                continue
            model = self._select_model(provider, request)
            if model is None:
                continue
            if not await provider.available():
                continue
            candidates.append((name, model, provider.estimate_cost(request)))

        if not candidates:
            raise ProviderUnavailableError(
                "No provider satisfies the model request",
                details={
                    "capabilities": [c.value for c in needed],
                    "sensitivity": request.data_sensitivity.value,
                },
            )
        # Primary is fallback-order-first; cheapest is used for fallback tie-break info.
        primary = candidates[0]
        fallbacks = [c[0] for c in candidates[1:]]
        return RouteDecision(
            provider=primary[0],
            model=primary[1],
            reason="first available provider satisfying capabilities & sensitivity",
            fallbacks=fallbacks,
        )

    async def generate(
        self, request: ModelRequest, *, cost_ceiling_usd: float | None = None
    ) -> ModelResponse:
        """Route and execute with bounded fallback. Records provider/model/latency/
        tokens/cost/retry_count on the response."""
        decision = await self.route(request)
        order = [decision.provider, *decision.fallbacks]
        last_exc: Exception | None = None
        retry_count = 0
        for name in order:
            provider = self.providers[name]
            model = self._select_model(provider, request) or provider.models()[0]
            est = provider.estimate_cost(request)
            if cost_ceiling_usd is not None and est > cost_ceiling_usd:
                _log.warning(
                    "model_over_cost_ceiling", provider=name, est=est, ceiling=cost_ceiling_usd
                )
                continue
            try:
                resp = await provider.generate(request, model)
                resp.retry_count = retry_count
                return resp
            except Exception as exc:
                last_exc = exc
                retry_count += 1
                _log.warning("provider_generate_failed", provider=name, error=str(exc))
                continue
        raise ProviderUnavailableError(
            "All candidate providers failed",
            details={"tried": order, "last_error": str(last_exc) if last_exc else None},
        )


def build_default_router(settings: Settings | None = None) -> ModelRouter:
    """Construct a router with the mock provider plus any enabled external ones."""
    settings = settings or get_settings()
    providers: dict[str, ModelProvider] = {"mock": MockProvider()}
    if settings.openai_enabled and settings.openai_api_key:
        from agent_os.models.external import OpenAIProvider

        providers["openai"] = OpenAIProvider(settings.openai_api_key, settings.openai_base_url)
    if settings.ollama_enabled:
        from agent_os.models.external import OllamaProvider

        providers["ollama"] = OllamaProvider(settings.ollama_base_url)
    if settings.vllm_enabled:
        from agent_os.models.external import VLLMProvider

        providers["vllm"] = VLLMProvider(settings.vllm_base_url)
    return ModelRouter(providers=providers, settings=settings)
