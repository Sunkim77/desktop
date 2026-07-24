"""Domain plug-in contract (ADR-0002). A domain provides a manifest describing
its graph, versions, IO models, policy requirements, and a graph factory. The
runtime kernel discovers and registers domains without any central switch.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel

from agent_os.state.schema import CHECKPOINT_VERSION, STATE_SCHEMA_VERSION

if TYPE_CHECKING:
    from agent_os.graphs.executor import NodeContext, NodeResult
    from agent_os.policy.engine import PolicyConfig
    from agent_os.state.schema import RunState
    from agent_os.verification.pipeline import Verifier

END = "__end__"
START = "__start__"

# A node is an async function (ctx, state) -> NodeResult.
NodeFn = Callable[["NodeContext", "RunState"], "Awaitable[NodeResult]"]


@dataclass
class GraphSpec:
    """The concrete executable graph produced by a domain's factory."""

    name: str
    version: str
    entry: str
    nodes: Mapping[str, NodeFn]
    verifier: Verifier | None = None

    def validate(self) -> None:
        if self.entry not in self.nodes and self.entry != END:
            raise ValueError(f"Graph '{self.name}' entry node '{self.entry}' is not defined")


class GraphFactory(Protocol):
    def __call__(self) -> GraphSpec: ...


@dataclass
class DomainManifest:
    """What a domain package exports as ``MANIFEST``."""

    name: str
    version: str  # semantic version of the graph
    summary: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    factory: GraphFactory
    # Compatibility contract (see graphs.compat).
    runtime_min_version: str = "0.1.0"
    state_schema_version: int = STATE_SCHEMA_VERSION
    checkpoint_version: int = CHECKPOINT_VERSION
    # Policy the domain requires (merged into the engine at registration).
    policy_config: PolicyConfig | None = None
    required_permissions: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    eval_cases: list[str] = field(default_factory=list)

    def build(self) -> GraphSpec:
        spec = self.factory()
        spec.validate()
        return spec
