"""Structural validation: cycles and missing edges are rejected at submission."""

from __future__ import annotations

import pytest

from control_plane.spec import GraphSpec, SpecError


def test_missing_edge_is_rejected():
    spec = {
        "nodes": [
            {"key": "a", "type": "work", "depends_on": ["ghost"]},
        ]
    }
    with pytest.raises(SpecError, match="unknown node 'ghost'"):
        GraphSpec.parse(spec)


def test_self_dependency_is_rejected():
    spec = {"nodes": [{"key": "a", "type": "work", "depends_on": ["a"]}]}
    with pytest.raises(SpecError, match="depends on itself"):
        GraphSpec.parse(spec)


def test_two_node_cycle_is_rejected():
    spec = {
        "nodes": [
            {"key": "a", "type": "work", "depends_on": ["b"]},
            {"key": "b", "type": "work", "depends_on": ["a"]},
        ]
    }
    with pytest.raises(SpecError, match="cycle"):
        GraphSpec.parse(spec)


def test_longer_cycle_is_rejected():
    spec = {
        "nodes": [
            {"key": "a", "type": "work", "depends_on": ["c"]},
            {"key": "b", "type": "work", "depends_on": ["a"]},
            {"key": "c", "type": "work", "depends_on": ["b"]},
        ]
    }
    with pytest.raises(SpecError, match="cycle"):
        GraphSpec.parse(spec)


def test_duplicate_keys_are_rejected():
    spec = {
        "nodes": [
            {"key": "a", "type": "work"},
            {"key": "a", "type": "work"},
        ]
    }
    with pytest.raises(SpecError, match="duplicate"):
        GraphSpec.parse(spec)


def test_valid_dag_is_accepted():
    spec = {
        "nodes": [
            {"key": "a", "type": "work"},
            {"key": "b", "type": "work", "depends_on": ["a"]},
            {"key": "c", "type": "work", "depends_on": ["a", "b"]},
        ]
    }
    parsed = GraphSpec.parse(spec)
    assert [n.key for n in parsed.nodes] == ["a", "b", "c"]


def test_control_plane_rejects_cyclic_run(plane):
    spec = {
        "nodes": [
            {"key": "a", "type": "work", "depends_on": ["b"]},
            {"key": "b", "type": "work", "depends_on": ["a"]},
        ]
    }
    with pytest.raises(SpecError):
        plane.create_run(spec)
