"""Executor protocol and a zero-credential deterministic executor.

Executors are replaceable. The control plane hands an executor only what a node
is entitled to see — its own typed input and the verified outputs of its declared
upstream dependencies — and receives back a JSON-compatible result. The plane
then runs the verification gate and owns every retry or transition decision. An
executor never touches workflow state.

Keep credentials and model selection out of workflow definitions and inside the
executor adapter. See ``README.md`` for what a production LLM adapter should add.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class Executor(Protocol):
    """The single method a worker calls to run a node.

    Parameters
    ----------
    node_type:
        The node's declared type, used to select behaviour.
    node_key:
        The node's key within its run (useful for idempotency keys).
    node_input:
        The node's typed input payload.
    upstream:
        A mapping of upstream node key to that node's verified output.
    """

    def execute(
        self,
        node_type: str,
        node_key: str,
        node_input: dict[str, Any],
        upstream: dict[str, dict[str, Any]],
    ) -> dict[str, Any]: ...


class DeterministicExecutor:
    """A credential-free executor whose output is a pure function of its inputs.

    It is used by the local worker and the test suite so that a run can be driven
    to completion without any external service. The output folds together the
    node identity and the upstream outputs, which makes convergence observable:
    a node that depends on three upstreams reflects all three in its result.
    """

    def execute(
        self,
        node_type: str,
        node_key: str,
        node_input: dict[str, Any],
        upstream: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        summary = f"{node_type}:{node_key}"
        upstream_values = {
            key: out.get("value") for key, out in sorted(upstream.items())
        }
        value_parts = [summary]
        value_parts.extend(
            f"{k}={v}" for k, v in upstream_values.items() if v is not None
        )
        return {
            "value": " | ".join(value_parts),
            "node_type": node_type,
            "node_key": node_key,
            "input": node_input,
            "upstream": upstream_values,
        }
