# Agenting Desk migration

Agenting is the studio at [agenting.tech](https://agenting.tech/). [Agenting Desk](https://agenting.tech/desk) is the desktop workspace formerly called codex-stats. Its [leaderboard](https://agenting.tech/desk/leaderboard) remains opt-in.

## Installing and upgrading

- New users can run `pipx install agenting-desk` and launch `agenting-desk`.
- Existing users can run `pipx upgrade codex-stats` and launch `codex-stats`.
- Each pipx environment has its own command. Both read the original settings, caches, worktrees, device ID and `CODEX_STATS_*` variables.

## Maintaining compatibility

The source remains in `src/codex_stats`. Setuptools installs it as `agenting_desk` so uninstalling the previous release during a pip upgrade cannot delete the new dependency. The legacy wheel provides the old console script and a module for existing protocol handlers. Keep both versions and the dependency pin aligned. See [deployment notes](../DEPLOY.md).

The [website repository](https://github.com/vivek378521/agenting-web) uses the existing Vercel project. Preserve the Vercel hostname, original shell installers, submission API and signing protocol for older clients. Keep both original GitHub names unused to retain redirects.
