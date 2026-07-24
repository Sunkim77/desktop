# ADR-0002: Internal deterministic graph executor, LangGraph-compatible node contract

## Status
Accepted

## Context
LangGraph is the target orchestration framework. However, the kernel needs
deterministic, inspectable checkpointing keyed to our Postgres schema and
run-status state machine, plus fully deterministic tests without external state.

## Decision
Implement a small internal graph executor (`agent_os.graphs.executor`) whose node
signature `(state) -> NodeResult` and conditional-edge routing mirror LangGraph's
`StateGraph`. Checkpoints are written by the kernel after each node. LangGraph
remains a declared dependency and a documented adapter path; domains are written
against our node contract so they can be lifted onto LangGraph without rewrites.

## Consequences
- Deterministic, testable, checkpoint-aligned execution now.
- Clear migration path to LangGraph for advanced features (streaming, subgraphs).
