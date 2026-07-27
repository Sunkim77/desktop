"""Dependency-aware readiness computation.

The scheduler is pure: given the current status of every node and the dependency
edges, it decides which blocked nodes have become ready and whether the run has
reached a terminal state. It performs no I/O. The :mod:`control_plane.service`
layer applies its decisions inside a transaction.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import NodeStatus, RunStatus


@dataclass
class NodeView:
    key: str
    status: NodeStatus


def newly_ready(
    nodes: list[NodeView],
    dependencies: dict[str, list[str]],
) -> list[str]:
    """Return the keys of blocked nodes whose upstreams have all succeeded.

    Fan-out falls out naturally: when one node succeeds, every blocked dependent
    whose remaining upstreams are also satisfied becomes ready in the same pass.
    Convergence is the mirror image: a node with several upstreams stays blocked
    until the last of them succeeds.
    """
    status = {node.key: node.status for node in nodes}
    ready: list[str] = []
    for node in nodes:
        if node.status is not NodeStatus.blocked:
            continue
        upstreams = dependencies.get(node.key, [])
        if all(status.get(dep) is NodeStatus.succeeded for dep in upstreams):
            ready.append(node.key)
    return ready


def terminal_run_status(nodes: list[NodeView]) -> RunStatus | None:
    """Decide whether the run has finished, and how.

    - Any failed node makes the whole run failed (terminal).
    - All nodes succeeded makes the run succeeded (terminal).
    - Otherwise the run is still running.
    """
    if any(node.status is NodeStatus.failed for node in nodes):
        return RunStatus.failed
    if nodes and all(node.status is NodeStatus.succeeded for node in nodes):
        return RunStatus.succeeded
    return None
