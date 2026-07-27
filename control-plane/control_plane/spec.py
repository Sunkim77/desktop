"""Typed DAG specification and structural validation.

A workflow is a directed acyclic graph of nodes. Each node declares its type
(which selects an executor behaviour), a typed input payload, the upstream nodes
it depends on, an optional verification gate, and a per-node retry budget. The
run itself carries a run-level attempt budget that bounds total retries.

Validation happens here, before any state is persisted, so that a structurally
invalid graph is rejected at submission time rather than deadlocking a worker.
Two failure modes are caught: edges pointing at nodes that do not exist, and
cycles that would make the graph impossible to schedule.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class SpecError(ValueError):
    """Raised when a submitted workflow specification is structurally invalid."""


class VerifierSpec(BaseModel):
    """A deterministic verification gate applied to a node's output.

    ``type`` selects a registered verifier; the remaining fields are passed to
    it as parameters. Verifiers are pure functions of the node output, so the
    same output always produces the same pass/fail decision.
    """

    type: str
    params: dict[str, Any] = Field(default_factory=dict)


class NodeSpec(BaseModel):
    """A single unit of work in the graph."""

    key: str
    type: str
    input: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    verifier: VerifierSpec | None = None
    max_retries: int = 0

    @field_validator("key", "type")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("must be a non-empty string")
        return value

    @field_validator("max_retries")
    @classmethod
    def _non_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("max_retries must be >= 0")
        return value


class GraphSpec(BaseModel):
    """A complete, validated workflow specification.

    Construct via :meth:`parse` (which runs structural validation) rather than
    the raw pydantic constructor when accepting untrusted input.
    """

    name: str = "workflow"
    attempt_budget: int = 64
    nodes: list[NodeSpec]

    @field_validator("attempt_budget")
    @classmethod
    def _positive_budget(cls, value: int) -> int:
        if value < 1:
            raise ValueError("attempt_budget must be >= 1")
        return value

    @classmethod
    def parse(cls, data: dict[str, Any]) -> "GraphSpec":
        """Parse and structurally validate a raw specification dictionary."""
        try:
            spec = cls.model_validate(data)
        except Exception as exc:  # pydantic ValidationError and friends
            raise SpecError(str(exc)) from exc
        spec.validate_structure()
        return spec

    def node_map(self) -> dict[str, NodeSpec]:
        return {node.key: node for node in self.nodes}

    def validate_structure(self) -> None:
        """Reject duplicate keys, missing edges, and cycles."""
        keys = [node.key for node in self.nodes]
        if not keys:
            raise SpecError("graph must contain at least one node")

        seen: set[str] = set()
        for key in keys:
            if key in seen:
                raise SpecError(f"duplicate node key: {key!r}")
            seen.add(key)

        self._validate_edges(seen)
        self._validate_acyclic()

    def _validate_edges(self, keys: set[str]) -> None:
        for node in self.nodes:
            for dep in node.depends_on:
                if dep not in keys:
                    raise SpecError(
                        f"node {node.key!r} depends on unknown node {dep!r}"
                    )
                if dep == node.key:
                    raise SpecError(f"node {node.key!r} depends on itself")

    def _validate_acyclic(self) -> None:
        """Detect cycles via Kahn's algorithm; the leftover nodes form the cycle."""
        nodes = self.node_map()
        indegree = {key: 0 for key in nodes}
        for node in self.nodes:
            for _dep in node.depends_on:
                indegree[node.key] += 1

        queue = [key for key, deg in indegree.items() if deg == 0]
        visited = 0
        # Build reverse adjacency: dep -> dependents.
        dependents: dict[str, list[str]] = {key: [] for key in nodes}
        for node in self.nodes:
            for dep in node.depends_on:
                dependents[dep].append(node.key)

        while queue:
            current = queue.pop()
            visited += 1
            for dependent in dependents[current]:
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    queue.append(dependent)

        if visited != len(nodes):
            remaining = sorted(key for key, deg in indegree.items() if deg > 0)
            raise SpecError(f"graph contains a cycle involving: {remaining}")
