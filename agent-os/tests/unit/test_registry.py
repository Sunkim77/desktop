import pytest
from agent_os.errors import GraphNotFoundError
from agent_os.graphs.compat import check_manifest_compat, semver_gte
from agent_os.graphs.registry import GraphRegistry
from domains.operations.manifest import MANIFEST as OPS
from domains.research.manifest import MANIFEST as RESEARCH


def test_register_and_get():
    reg = GraphRegistry()
    reg.register(RESEARCH)
    reg.register(OPS)
    assert reg.has("research")
    assert reg.get("research").version == "1.0.0"
    assert set(reg.list_names()) == {"research", "operations"}


def test_get_unknown_raises():
    reg = GraphRegistry()
    with pytest.raises(GraphNotFoundError):
        reg.get("nope")


def test_versioned_get():
    reg = GraphRegistry()
    reg.register(RESEARCH)
    assert reg.get("research", "1.0.0").version == "1.0.0"
    with pytest.raises(GraphNotFoundError):
        reg.get("research", "9.9.9")


def test_discovery_via_env(settings):
    # settings fixture sets AGENT_OS_DOMAINS; discovery should find both.
    reg = GraphRegistry()
    n = reg.discover(settings)
    assert n >= 2
    assert reg.has("research") and reg.has("operations")


def test_semver_and_compat():
    assert semver_gte("1.2.0", "1.1.9")
    assert not semver_gte("0.1.0", "0.2.0")
    report = check_manifest_compat("0.1.0", 1, 1)
    assert report.compatible


def test_incompatible_future_schema_rejected():
    reg = GraphRegistry()
    bad = RESEARCH  # copy with a future schema version
    import dataclasses

    future = dataclasses.replace(bad, state_schema_version=999, version="2.0.0")
    with pytest.raises(ValueError):
        reg.register(future)
