# Venture Foundry

A **startup studio in a plugin** for [Claude Code](https://code.claude.com).
Give it a one-line idea and it stands up a structured, research-backed venture
workspace — the founding documents a studio would produce before writing a line
of product code.

## What you get

- **`/venture:init "<your idea>"`** — turns a single sentence into a complete
  `ventures/<slug>/` workspace: one-pager, problem, market, customer, solution,
  business model, competition, go-to-market, MVP plan, risks, and metrics, plus
  a machine-readable `venture.json`.
- **`venture:venture-analyst` agent** — a skeptical market analyst the command
  delegates research to (competitors, sizing signals, trends, riskiest
  assumptions). You can also `@`-mention it directly for ad-hoc scans.

## Install / try it

Load it for a single session straight from a checkout:

```bash
claude --plugin-dir ./venture-foundry
```

Then, inside Claude Code:

```text
/venture:init "A mobile app that helps freelance designers invoice clients and chase late payments"
```

The command derives a name and slug, runs a light market scan, and writes the
workspace into `ventures/<slug>/` in your current project.

> **Note on the command prefix:** the plugin's manifest `name` is `venture`, so
> its commands are namespaced `/venture:…` (the directory it ships in is
> `venture-foundry/`). Claude Code namespaces commands and agents by the
> manifest `name`, not the folder name.

## The workspace it creates

```text
ventures/<slug>/
├── 00-one-pager.md        # executive summary & positioning
├── 01-problem.md          # the problem and who has it
├── 02-market.md           # sizing signals, trends, timing
├── 03-customer.md         # ICP, personas, jobs-to-be-done
├── 04-solution.md         # product concept & core features
├── 05-business-model.md   # pricing, revenue, unit economics
├── 06-competition.md      # landscape, differentiation, moat
├── 07-gtm.md              # beachhead segment & channels
├── 08-mvp.md              # smallest test + 30/60/90 milestones
├── 09-risks.md            # ranked risks & cheapest experiments
├── 10-metrics.md          # north-star metric & funnel
└── venture.json           # machine-readable metadata
```

Every document is filled with idea-specific content, and anything inferred
rather than sourced is labeled (`Assumption:` / `Estimate:`) so you know what
still needs validation.

## Design principles

- **Evidence over vibes.** Estimates are labeled as estimates; numbers are never
  fabricated as fact.
- **Proportional research.** A quick, honest scan — not a month-long report.
- **A starting point, not gospel.** The output is a draft to argue with and
  iterate on.

## Plugin layout

```text
venture-foundry/
├── .claude-plugin/
│   └── plugin.json        # manifest (name: "venture")
├── commands/
│   └── init.md            # the /venture:init command
├── agents/
│   └── venture-analyst.md # market-research subagent
├── README.md
└── LICENSE
```

## License

MIT — see [LICENSE](./LICENSE).
