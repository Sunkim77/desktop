"""Contracts for registered graphs, tools, artifact adapters, and the policy engine."""

import pytest
from agent_os.artifacts.store import LocalArtifactStore
from agent_os.graphs.contract import DomainManifest
from agent_os.policy.base import PolicyRequest
from agent_os.policy.engine import InProcessPolicyEngine
from agent_os.policy.opa import OPAPolicyEngine
from agent_os.tools.registry import build_default_registry


# -- graph contract ---------------------------------------------------------
def _manifests():
    from domains.operations.manifest import MANIFEST as OPS
    from domains.research.manifest import MANIFEST as RESEARCH

    return [RESEARCH, OPS]


@pytest.mark.parametrize("manifest", _manifests(), ids=lambda m: m.name)
def test_graph_manifest_contract(manifest: DomainManifest):
    assert manifest.name and manifest.version
    assert manifest.input_model.model_json_schema()
    assert manifest.output_model.model_json_schema()
    spec = manifest.build()
    assert spec.entry in spec.nodes
    # Every node is an async callable.
    import inspect

    for node in spec.nodes.values():
        assert inspect.iscoroutinefunction(node)


# -- tool contract ----------------------------------------------------------
@pytest.mark.parametrize("tool", build_default_registry().all(), ids=lambda t: t.meta.name)
def test_tool_contract(tool):
    m = tool.meta
    assert m.name and m.version and m.description
    assert tool.input_schema()["type"] == "object"
    assert tool.output_schema()["type"] == "object"
    assert m.side_effect_class is not None
    assert m.risk_level is not None
    assert m.timeout_seconds > 0


# -- artifact adapter contract ---------------------------------------------
async def test_local_artifact_store_contract(tmp_path):
    store = LocalArtifactStore(str(tmp_path))
    meta = await store.put(
        tenant_id="t", run_id="r", name="a.txt", data=b"hello", mime_type="text/plain"
    )
    assert meta.content_hash.startswith("sha256:")
    assert meta.size_bytes == 5
    assert await store.get_bytes(meta) == b"hello"
    # Content addressing: identical content → identical hash.
    meta2 = await store.put(tenant_id="t", run_id="r", name="b.txt", data=b"hello")
    assert meta2.content_hash == meta.content_hash


# -- policy engine contract (in-process + OPA via mocked transport) --------
async def test_policy_engine_contract():
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"result": {"decision": "allow", "reason_code": "ok", "explanation": "fine"}},
        )

    engines = [
        InProcessPolicyEngine(),
        OPAPolicyEngine("http://opa:8181", transport=httpx.MockTransport(handler)),
    ]
    req = PolicyRequest(tenant="t", actor="a", graph="g", requested_tool="knowledge_lookup")
    for engine in engines:
        res = await engine.evaluate(req)
        assert res.decision is not None
        assert res.policy_version
        assert res.reason_code
