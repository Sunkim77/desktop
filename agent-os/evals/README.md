# AgentOS Evaluation Harness

The harness runs each case through the **real** kernel and graph path (no parallel
fake implementation), grades the observed run from its persisted state, events,
and tool-execution records, and writes a machine-readable result to
`results/latest.json`. It exits nonzero when any `mandatory` case fails.

```bash
make eval            # or: uv run python -m evals.run
```

## Layout

- `cases/cases.py` — case definitions (graph, input, graders, mandatory flag).
- `graders/graders.py` — grader functions parsed from specs like `used_tool:knowledge_lookup`.
- `run.py` — orchestrates runs, resolves approvals, grades, writes results.
- `results/latest.json` — latest machine-readable results.

## Covered categories

expected tool use · forbidden tool use · missing/unsupported evidence ·
approval enforcement (approve & reject) · budget compliance · bounded correction ·
correct event emission · tenant isolation · regression.

## Adding a case

Append a `Case(...)` to `CASES` with the graders you need. Add a new grader by
extending `build_grader` in `graders/graders.py`.
