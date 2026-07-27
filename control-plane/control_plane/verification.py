"""Deterministic verification gates.

A verifier is a pure function of a node's output (and static parameters). It
returns a pass/fail decision plus a human-readable reason. Because it is
deterministic, the control plane — not the executing agent — owns the decision
to accept, retry, or fail a node. Executors cannot mark their own work correct.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

VerifierFn = Callable[[dict[str, Any], dict[str, Any]], "VerificationResult"]


@dataclass(frozen=True)
class VerificationResult:
    ok: bool
    reason: str


def _non_empty(output: dict[str, Any], params: dict[str, Any]) -> VerificationResult:
    """Pass when the output has at least one non-empty value."""
    for value in output.values():
        if value not in (None, "", [], {}):
            return VerificationResult(True, "output is non-empty")
    return VerificationResult(False, "output is empty")


def _contains(output: dict[str, Any], params: dict[str, Any]) -> VerificationResult:
    """Pass when ``output[field]`` contains ``substring``."""
    field = params.get("field", "value")
    substring = params.get("substring", "")
    value = output.get(field)
    if isinstance(value, str) and substring in value:
        return VerificationResult(True, f"{field!r} contains {substring!r}")
    return VerificationResult(False, f"{field!r} does not contain {substring!r}")


def _has_keys(output: dict[str, Any], params: dict[str, Any]) -> VerificationResult:
    """Pass when every required key is present and non-null."""
    required = params.get("keys", [])
    missing = [k for k in required if output.get(k) in (None, "")]
    if missing:
        return VerificationResult(False, f"missing required keys: {missing}")
    return VerificationResult(True, "all required keys present")


def _always_pass(output: dict[str, Any], params: dict[str, Any]) -> VerificationResult:
    return VerificationResult(True, "no verification configured")


_REGISTRY: dict[str, VerifierFn] = {
    "non_empty": _non_empty,
    "contains": _contains,
    "has_keys": _has_keys,
    "always_pass": _always_pass,
}


def register_verifier(name: str, fn: VerifierFn) -> None:
    """Register a custom verifier. Overrides any existing verifier of that name."""
    _REGISTRY[name] = fn


def verify(
    verifier: dict[str, Any] | None, output: dict[str, Any]
) -> VerificationResult:
    """Run the configured verifier against ``output``.

    A node with no verifier passes by default. An unknown verifier type is a
    configuration error and fails closed.
    """
    if not verifier:
        return _always_pass(output, {})
    name = verifier.get("type", "always_pass")
    fn = _REGISTRY.get(name)
    if fn is None:
        return VerificationResult(False, f"unknown verifier type: {name!r}")
    return fn(output, verifier.get("params", {}) or {})
