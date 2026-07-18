# CLAUDE.md

Guidance for [Claude Code](https://code.claude.com/docs) (and other agents) when
working in this repository.

## Project overview

GitHub Desktop is an open-source, [Electron](https://www.electronjs.org/)-based
Git client. It is written in [TypeScript](https://www.typescriptlang.org) and
uses [React](https://reactjs.org/). The MIT license does not cover GitHub's
trademarks and logos — do not modify or redistribute the Invertocat marks under
`app/static/logos`.

## Toolchain

This repo pins its toolchain — match these versions:

- **Node.js**: `22.14.0` (see `.nvmrc` / `.node-version`; use `nvm use`)
- **Yarn**: `1.x`, vendored at `vendor/yarn-1.21.1.js` — always use `yarn`, never `npm`
- **Python**: `3.9.x` (needed by some native module builds)

## Common commands

```bash
yarn                 # install dependencies
yarn build:dev       # development build
yarn start           # launch the app (compiles changes in the background)
yarn test            # run unit tests (alias for test:unit)
yarn lint            # prettier + eslint
yarn lint:fix        # auto-fix formatting and lint issues
```

Reload the running app with <kbd>Ctrl/Cmd+Alt+R</kbd> to pick up changes. If you
edit anything under `app/src/main-process`, re-run `yarn build:dev` then
`yarn start` for the change to take effect.

### Running specific tests

`yarn test:unit <file>` runs a single test file; `yarn test:unit <directory>`
runs matching tests in a directory; add `--test-name-pattern <pattern>` to
filter by test name.

## Layout

- `app/src/` — application source
  - `main-process/` — Electron main process (rebuild required after edits)
  - `ui/` — React components
  - `lib/` — shared, non-UI logic
  - `cli/` — the `github` CLI entry point
- `app/test/` — unit tests
- `docs/contributing/` — setup, styleguide, linting, and tooling docs
- `eslint-rules/` — custom lint rules for this repo
- `script/` — build, packaging, and release scripts

## Conventions

- Follow the existing [style guide](docs/contributing/styleguide.md) and
  [linting rules](docs/contributing/linting.md). Formatting is enforced by
  Prettier — run `yarn lint:fix` before committing.
- Match the surrounding code's patterns, naming, and comment density rather than
  introducing new idioms.
- User-facing changes need a changelog entry in `changelog.json`
  (`yarn validate-changelog` checks it).
- Keep the platform matrix in mind (macOS, Windows, Linux) when touching
  main-process or filesystem code.

## Before you commit

Run `yarn lint` and `yarn test`, and make sure the app still builds with
`yarn build:dev`. See [`docs/contributing/setup.md`](docs/contributing/setup.md)
for the full development workflow.
