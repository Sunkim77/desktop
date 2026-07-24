# ADR-0006: Explicit run-status state machine

## Status
Accepted

## Decision
Run status is an explicit state machine (`created → queued → running →
{waiting_for_approval, retrying, completed, failed, cancelled}`) with a fixed
transition table. Illegal transitions raise `IllegalStateTransition`. Terminal
states are `completed`, `failed`, `cancelled`.

## Consequences
Prevents inconsistent lifecycle bugs; transitions are unit-tested and enforced
at the persistence boundary.
