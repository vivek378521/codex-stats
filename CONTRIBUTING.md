# Contributing

## Local setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip setuptools
python -m pip install -e .
```

## Run tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Build a distribution

```bash
python -m pip install -e ".[dev]"
python -m build
```

## Rebuild Agent Canvas assets

The dashboard uses committed React assets, so Node.js is only needed when changing the
frontend. Use Node 22 or newer:

```bash
cd frontend/canvas
npm ci
npm run typecheck
npm run build
```

The build writes `src/codex_stats/canvas.js` and `src/codex_stats/canvas.css`; commit both
generated files with the frontend source.

Run the browser tests from `frontend/canvas` after rebuilding the assets.

```bash
npx playwright install chromium --only-shell
npm test
```

Playwright runs the CLI against temporary homes with synthetic logs. It checks the
offline file, both live entry points, local-only requests and seven write-to-screen
updates in Chromium. Each update must appear within two seconds. Set `PYTHON` to an
absolute Python 3.11+ executable path to override `python3`. See the
[Canvas architecture and test plan](docs/agent-canvas.md).

## Build a desktop bundle

```bash
python -m pip install -e ".[packaging]"
python packaging/build_app.py
```

Artifacts land in `dist/desktop/artifacts`. The desktop release workflow builds macOS, Windows, and Linux bundles on tags.

## Before publishing

- bump the version in `pyproject.toml`
- run tests
- build the package locally

### Synthetic dashboard benchmark

From the repository root, run `PYTHONPATH=src python scripts/benchmark.py`. It times one combined Overview scope, comparison data, the Canvas snapshot and HTML rendering for 1,000, 10,000 and 50,000 fictional sessions. It excludes source ingestion, separate per-agent scopes, browser rendering and tool-heavy histories.

For browser timings, run `node frontend/canvas/test/benchmark.mjs` after building the assets and installing Chromium. This generates a temporary 50,000-session report and measures three runs of opening Home, editing global search and opening Projects. Search measures synchronous input handling through layout, excluding paint. Use the same machine and browser version for comparisons.
