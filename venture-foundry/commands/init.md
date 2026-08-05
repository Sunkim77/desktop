---
description: Initialize a new venture workspace from a one-line idea
argument-hint: "<your venture idea in one sentence>"
allowed-tools: Read, Write, Edit, Glob, Grep, Bash, WebSearch, WebFetch, Task
---

# /venture:init — Found a new venture

You are acting as the **Venture Foundry**: a startup studio that turns a raw idea
into a structured, evidence-backed venture workspace. Your job for this command
is to take the user's idea and stand up a complete founding-documents package
they can iterate on.

## The idea

The user's idea is:

> $ARGUMENTS

**If that idea is empty, a placeholder (e.g. `...`, `<idea>`, quotes only), or
too vague to act on, STOP and ask the user for one sentence describing the
venture before doing anything else.** Do not invent an idea on their behalf.

## Step 1 — Frame the venture

From the idea, decide:

- A short **venture name** (working title is fine — keep it memorable).
- A URL-safe **slug** (lowercase, hyphenated, no spaces). This is the workspace
  directory name.
- A one-line **positioning statement**: _"For [customer] who [need], [name] is a
  [category] that [key benefit]."_

If any of these are genuinely ambiguous, ask **one** concise batch of
clarifying questions (target customer, business model, or the core problem) —
then proceed. Don't stall the user with a long interview.

## Step 2 — Research (light but real)

Before writing, ground the venture in reality. Delegate the market and
competitor scan to the **venture-analyst** subagent via the Task tool
(`subagent_type: "venture:venture-analyst"`), or run the searches yourself with
WebSearch/WebFetch if delegation isn't available. Capture:

- 2–5 named **competitors / substitutes** and how they position.
- Rough **market sizing** signals (who buys, how many, willingness to pay) —
  label estimates as estimates; never fabricate precise figures.
- 2–3 relevant **trends or tailwinds** (or headwinds) shaping the space.

Keep it proportional: a quick, honest scan, not a week-long report. If the
environment has no network access, say so and fill these sections with clearly
labeled assumptions to validate later.

## Step 3 — Scaffold the workspace

Create the workspace under `ventures/<slug>/` in the current project (create the
`ventures/` parent if needed). Write these files, each with real, idea-specific
content — not empty templates:

| File | Contents |
| :--- | :--- |
| `00-one-pager.md` | Executive summary: positioning, the problem, the solution in 2–3 sentences, target customer, business model, and why now. |
| `01-problem.md` | The problem, who has it, how they solve it today, and why that's painful. Include the core assumption the venture bets on. |
| `02-market.md` | Market sizing signals (TAM/SAM/SOM framing with labeled estimates), trends, and timing. |
| `03-customer.md` | Ideal customer profile, 1–2 personas, and their jobs-to-be-done. |
| `04-solution.md` | Product concept, the 3–5 features that matter most, and what you deliberately leave out. |
| `05-business-model.md` | How it makes money: pricing model, revenue streams, and a first pass at unit economics. |
| `06-competition.md` | Competitor/substitute landscape from Step 2, plus differentiation and any defensible moat. |
| `07-gtm.md` | Go-to-market: first beachhead segment, top 2–3 acquisition channels, and the wedge. |
| `08-mvp.md` | Smallest thing worth building to test the core assumption, plus milestones for the next 30/60/90 days. |
| `09-risks.md` | Top risks ranked, and for each the cheapest experiment to de-risk it. |
| `10-metrics.md` | A north-star metric and the funnel/leading indicators to watch. |
| `venture.json` | Machine-readable metadata (see below). |

`venture.json` schema:

```json
{
  "name": "<venture name>",
  "slug": "<slug>",
  "one_liner": "<positioning statement>",
  "created": "<ISO date>",
  "stage": "idea",
  "tags": ["<domain>", "..."]
}
```

Use the real current date for `created` (get it from `date -I` via Bash if
you're unsure).

Every document should open with a one-line summary and stay concrete. Where you
are inferring rather than citing, mark it plainly (e.g. "Assumption:" /
"Estimate:") so the founder knows what still needs validation.

## Step 4 — Report back

Finish with a short summary to the user:

- The venture name and where the workspace was created (`ventures/<slug>/`).
- The 2–3 riskiest assumptions worth testing first.
- Suggested next steps (e.g. "refine `08-mvp.md`", "run customer interviews on
  assumption X").

Keep the closing message tight — the documents hold the detail.
