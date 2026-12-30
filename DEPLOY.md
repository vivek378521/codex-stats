# Deploying Agenting Desk

This repository ships three surfaces:

| Surface | Artifact | Pipeline |
| --- | --- | --- |
| PyPI | `agenting-desk` and `codex-stats` wheels and sdists | `.github/workflows/publish.yml` |
| GitHub release | Desktop bundles for macOS, Windows, Linux | `.github/workflows/desktop.yml` |
| Leaderboard site | `codex-stats-leaderboard.vercel.app` | `../codex-stats-leaderboard` on Vercel |

A dashboard/package change only needs Part A. Change the site only when `public/`,
`api/`, `lib/`, or `vercel.json` in the leaderboard repo changes. `run.sh` installs the
latest PyPI release, so a package-only release does not require a site deploy.

## Part A: Release the package and desktop apps

### 1. Prepare

The GitHub environment `pypi` holds two project-restricted secrets. Use `AGENTING_DESK_PYPI_TOKEN` for `agenting-desk` and `CODEX_STATS_PYPI_TOKEN` for `codex-stats`. Verify the names with `gh secret list --env pypi`. Reruns skip existing files, so check the published artifacts after a retry. A manual run from main can publish any missing files for the current version.

- [ ] Start from `main` with a clean unrelated working tree.
- [ ] Set the new semver in `pyproject.toml` and `packaging/legacy/pyproject.toml`, including the exact dependency pin (`version = "x.y.z"`).
- [ ] Add `## [x.y.z] - YYYY-MM-DD` to `CHANGELOG.md`.
- [ ] Update README only if install steps, commands, or supported platforms changed.

```bash
git fetch origin
git switch main
git pull --ff-only
git status --short
```

### 2. Verify locally

```bash
uv venv .venv
uv pip install -e ".[dev]" --python .venv/bin/python
.venv/bin/ruff check src tests
.venv/bin/mypy src/codex_stats
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
```

- [ ] Lint, type check, and all tests pass.

Optional dashboard smoke test:

```bash
PYTHONPATH=src .venv/bin/python - <<'PY'
from codex_stats.config import Paths
from codex_stats.cli import _build_dashboard
from codex_stats.display import format_dashboard_html
from pathlib import Path
html = format_dashboard_html(_build_dashboard(Paths.discover()))
Path("/tmp/codex-stats-dashboard.html").write_text(html)
print("/tmp/codex-stats-dashboard.html")
PY
agenting-desk
```

### 3. Commit, push, and tag

```bash
git add pyproject.toml CHANGELOG.md DEPLOY.md src tests
git commit -m "Clean up dashboard controls"
git push origin main
git tag -a vX.Y.Z -m "vX.Y.Z"
git push origin vX.Y.Z
```

The tag starts both workflows. Do not create a GitHub release manually first; the
`desktop` workflow creates or updates the release and attaches the bundles.

### 4. Watch the workflows

```bash
gh run list --workflow publish.yml --limit 5
gh run watch <publish-run-id> --exit-status

gh run list --workflow desktop.yml --limit 5
gh run watch <desktop-run-id> --exit-status
```

- [ ] `publish`: test, build, and `publish-pypi` are green.
- [ ] `desktop`: macOS arm64, macOS Intel, Windows, and Linux builds are green.
- [ ] The desktop release job attached every bundle.
- [ ] `main` CI is green.

If the desktop release job did not run, dispatch it against the existing tag:

```bash
gh workflow run desktop.yml -f tag=vX.Y.Z
```

### 5. Verify PyPI

```bash
curl -fsSL https://pypi.org/pypi/agenting-desk/json | python3 -c '
import json, sys
d = json.load(sys.stdin)
v = d["info"]["version"]
print("version:", v)
print("\n".join(f["filename"] for f in d["releases"][v]))
'
```

- [ ] The reported version is `x.y.z`.
- [ ] The wheel and sdist are listed.
- [ ] `https://pypi.org/project/agenting-desk/x.y.z/` renders.

### 6. Verify the GitHub release

```bash
gh release view vX.Y.Z --json assets --jq '.assets[].name'
```

- [ ] macOS `.dmg` and `.zip` for Apple Silicon and Intel.
- [ ] Windows `.zip` containing `CodexStats.exe`.
- [ ] Linux `.tar.gz` containing `CodexStats`.
- [ ] Release notes were generated or edited.

### 7. Upgrade the local install

```bash
pipx upgrade agenting-desk
# or
uv tool upgrade agenting-desk
agenting-desk
```

- [ ] The toolbar shows one source row, one filter row, and one right-aligned action row.
- [ ] `Token Wrapped`, `Copy Summary`, `Submit to Leaderboard`, and `Export` align.
- [ ] No horizontal scroll at 1024, 960, or 500 px.
- [ ] `Submit to Leaderboard` still opens its dialog and submits.
- [ ] The machine still updates the intended leaderboard row (the device id in
      `~/.config/codex-stats/device-id` or `$XDG_CONFIG_HOME/codex-stats/device-id`).

## Part B: Deploy the leaderboard site

Only when the site itself changed.

```bash
cd ../codex-stats-leaderboard
git switch main
git pull --ff-only
npm test
npm run deploy
```

`npm run deploy` runs `vercel --prod`. Always deploy from `main`.

- [ ] `curl -fsSL https://agenting.tech/desk/install.sh | bash -n` passes.
- [ ] `curl -fsSL -o /dev/null -w '%{http_code}\n' https://agenting.tech/desk/install.sh` returns `200`.
- [ ] `curl -fsSL -o /dev/null -w '%{http_code}\n' 'https://agenting.tech/api/leaderboard?limit=5'` returns `200`.
- [ ] The homepage advertises only the `run.sh` command.
- [ ] `git status --short` is clean and no `.env` file is staged.

## Part C: Rollback

- [ ] Do not reuse a version that was published.
- PyPI: yank the bad release, then publish a new patch.
  `python3 -m twine yank codex-stats x.y.z` (or use the PyPI UI).
- GitHub: delete the bad release assets or mark the release as a draft, then rebuild the
  fixed tag after the patch.
- Vercel: promote the previous deployment in the Vercel dashboard.
- Leaderboard data: keep `submission_log` append-only. Remove a bad `entries` row with a
  one-off `@libsql/client` script guarded by `--apply`.

## Credentials and secrets

- Rotate both PyPI environment secrets if their shared parent token is revoked. Keep the parent credential local. Token-based publication disables PyPI attestations.
- Vercel deploys from the linked project. Keep `.env` local.
- Never commit `.env`, `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`, or
  `LEADERBOARD_SUBMIT_KEY`.
