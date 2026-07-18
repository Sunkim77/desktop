# AGENTS.md

Instructions for AI coding agents (OpenAI Codex CLI, and others that read
`AGENTS.md`) working in this repository. Claude Code reads `CLAUDE.md`, which
carries the same guidance.

## Project overview

GitHub Desktop is an open-source, Electron-based Git client written in
TypeScript, using React for the UI. It targets macOS, Windows, and Linux. The
MIT license does not cover GitHub's trademarks and logos — do not alter or
redistribute the marks under `app/static/logos`.

## Toolchain

The toolchain is pinned; match these versions:

- **Node.js** `22.14.0` (`.nvmrc` / `.node-version`)
- **Yarn** `1.x`, vendored at `vendor/yarn-1.21.1.js` — use `yarn`, never `npm`
- **Python** `3.9.x` (used by some native module builds)

## Setup and build commands

```bash
yarn                 # install dependencies
yarn build:dev       # development build
yarn start           # launch the app (recompiles in the background)
yarn test            # run unit tests
yarn lint            # prettier + eslint
yarn lint:fix        # auto-fix formatting and lint issues
```

Reload the running app with Ctrl/Cmd+Alt+R to pick up UI changes. After editing
anything under `app/src/main-process`, re-run `yarn build:dev` then `yarn start`.

Run a single test file with `yarn test:unit <file>`, or filter by name with
`--test-name-pattern <pattern>`.

## Code layout

- `app/src/` — application source
  - `main-process/` — Electron main process (rebuild after edits)
  - `ui/` — React components
  - `lib/` — shared, non-UI logic
  - `cli/` — the `github` CLI entry point
- `app/test/` — unit tests
- `docs/contributing/` — setup, styleguide, linting, tooling docs
- `eslint-rules/` — custom lint rules
- `script/` — build, packaging, and release scripts

## Conventions

- Follow the [style guide](docs/contributing/styleguide.md) and
  [linting rules](docs/contributing/linting.md); Prettier enforces formatting.
- Match the surrounding code's patterns, naming, and comment density.
- Add a `changelog.json` entry for user-facing changes
  (`yarn validate-changelog` verifies it).
- Consider all three platforms (macOS, Windows, Linux) when touching
  main-process or filesystem code.

## Checks before committing

Run `yarn lint` and `yarn test`, and confirm the app still builds with
`yarn build:dev`. Full workflow:
[`docs/contributing/setup.md`](docs/contributing/setup.md).
