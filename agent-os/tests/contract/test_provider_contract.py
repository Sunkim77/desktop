"""Common provider contract. Runs against the mock provider and each external
adapter through a MOCKED httpx transport (no real network / keys required).
"""

import httpx
import pytest
from agent_os.models.base import Capability, ModelRequest
from agent_os.models.external import OllamaProvider, OpenAIProvider, VLLMProvider
from agent_os.models.mock import MockProvider


def _openai_style_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": []})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "mocked reply"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            },
        )

    return httpx.MockTransport(handler)


def _providers():
    t = _openai_style_transport()
    return [
        MockProvider(),
        OpenAIProvider("test-key", transport=t),
        OllamaProvider("http://ollama:11434", transport=t),
        VLLMProvider("http://vllm:8000/v1", transport=t),
    ]


@pytest.mark.parametrize("provider", _providers(), ids=lambda p: p.name)
async def test_provider_declares_capabilities(provider):
    assert Capability.CHAT in provider.capabilities()
    assert provider.models()


@pytest.mark.parametrize("provider", _providers(), ids=lambda p: p.name)
async def test_provider_generate_contract(provider):
    resp = await provider.generate(ModelRequest(prompt="hello"), provider.models()[0])
    assert resp.provider == provider.name
    assert isinstance(resp.text, str) and resp.text
    assert resp.usage.total_tokens >= 0
    assert resp.estimated_cost_usd >= 0


@pytest.mark.parametrize("provider", _providers(), ids=lambda p: p.name)
async def test_provider_availability_is_bool(provider):
    assert isinstance(await provider.available(), bool)


async def test_estimate_cost_is_nonnegative():
    for provider in _providers():
        assert provider.estimate_cost(ModelRequest(prompt="x", max_tokens=100)) >= 0
