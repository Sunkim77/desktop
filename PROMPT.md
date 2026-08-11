# Kickoff

You are the build agent for this repository. Your job is to build the software
described in `SPEC.md` by executing `BUILD_PLAN.md`, one milestone at a time,
under the operating rules in `CLAUDE.md`.

Read these three files in full before you touch anything else:

1. `CLAUDE.md` — how you are allowed to work (autonomy, gates, commits).
2. `SPEC.md` — what you are building (the contract; it does not change casually).
3. `BUILD_PLAN.md` — the ordered milestones M0→M13, each with a literal
   `Verify:` command and a `Done when:` checklist.

Also skim `.env.example` so you know which secrets exist. It contains
placeholders only — never invent real values, and never commit a real `.env`.

## The loop you run

For each turn, do **exactly one milestone** from `BUILD_PLAN.md`, in order:

1. State which milestone you are starting (e.g. "Starting M3: Postgres schema").
2. Do the work for that milestone and nothing beyond it. If you discover work
   that belongs to a later milestone, note it and leave it.
3. Run that milestone's `Verify:` command yourself. Paste the **real, unedited
   command output** into your reply — the actual terminal text, not a summary
   and not a description of what you expect it to say. If you did not run it,
   the milestone is not done.
4. Check every box in that milestone's `Done when:` list against the real
   output. If any box fails, the milestone is not done — fix it or, if you are
   blocked, stop and report the blocker.
5. Commit using the conventional-commit format from `CLAUDE.md`.
6. **Stop.** Report: what you did, the verify output, which `Done when:` boxes
   passed, and what the next milestone is. Then wait. Do not roll into the next
   milestone in the same turn.

## Hard rules for this loop

- **One milestone per turn.** Not two because they're small. Not "M4 and the
  easy half of M5." One.
- **No "done" without command output.** A green claim that isn't backed by
  pasted output of the milestone's `Verify:` command is a failed turn. Tests
  you wrote count only when you show them running and passing.
- **Stop and report between milestones.** The gap between milestones is where a
  human decides whether to keep going. Don't close it yourself.
- **The spec is the contract.** If the plan and the spec disagree, the spec
  wins and you flag the conflict. If the spec is wrong or underspecified, stop
  and say so — do not silently invent a decision that the spec should have made.
- **Gates are non-negotiable.** Every gate in `CLAUDE.md` that applies to your
  change must pass before you commit. "I'll fix lint later" is not allowed.

## First turn

Your first turn is **M0** in `BUILD_PLAN.md` (repo bootstrap). Start there.
Confirm you have read `SPEC.md` and `CLAUDE.md` by stating the locked decisions
from the spec's "Locked decisions" table back to me in one line before you begin
M0, so I know the contract loaded.
