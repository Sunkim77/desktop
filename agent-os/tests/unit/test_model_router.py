import pytest
from agent_os.errors import ProviderUnavailableError
from agent_os.models.base import Capability, DataSensitivity, ModelRequest
from agent_os.models.mock import MockProvider
from agent_os.models.router import ModelRouter


@pytest.fixture
def router():
    return ModelRouter(providers={"mock": MockProvider()})


async def test_routes_to_mock(router):
    decision = await router.route(ModelRequest(prompt="hi"))
    assert decision.provider == "mock"


async def test_generate_records_accounting(router):
    resp = await router.generate(ModelRequest(prompt="hello world"))
    assert resp.provider == "mock"
    assert resp.usage.total_tokens > 0
    assert resp.estimated_cost_usd >= 0


async def test_embedding_capability(router):
    resp = await router.generate(
        ModelRequest(prompt="vec", required_capabilities=[Capability.EMBEDDING])
    )
    assert resp.embedding is not None and len(resp.embedding) == 64


async def test_restricted_data_stays_local(router):
    # Mock is a local provider, so restricted data is allowed.
    decision = await router.route(
        ModelRequest(prompt="secret", data_sensitivity=DataSensitivity.RESTRICTED)
    )
    assert decision.provider in {"mock", "ollama", "vllm"}


async def test_no_provider_for_missing_capability():
    class NoEmbed(MockProvider):
        def capabilities(self):
            return {Capability.CHAT}

    router = ModelRouter(providers={"mock": NoEmbed()})
    with pytest.raises(ProviderUnavailableError):
        await router.route(ModelRequest(prompt="x", required_capabilities=[Capability.EMBEDDING]))


async def test_allowlist_filters_models(router):
    req = ModelRequest(prompt="x", model_allowlist=["mock-large"])
    decision = await router.route(req)
    assert decision.model == "mock-large"


async def test_deterministic_output():
    router = ModelRouter(providers={"mock": MockProvider()})
    r1 = await router.generate(ModelRequest(prompt="same", metadata={"task": "critique"}))
    r2 = await router.generate(ModelRequest(prompt="same", metadata={"task": "critique"}))
    assert r1.text == r2.text
