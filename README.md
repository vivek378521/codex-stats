# codex-stats

See how often you use your coding agents, how many tokens they consume, and what that usage costs. codex-stats reads session history from Codex, Claude Code, OpenCode, Hermes, and DeepSeek Harness on your machine and opens a local report in your browser.

## Open your first report

On macOS or Linux, install codex-stats and open the dashboard in one command.

```sh
curl -fsSL https://codex-stats-leaderboard.vercel.app/run.sh | bash
```

Or install it with Python 3.11 or newer and pipx.

```sh
pipx install codex-stats
codex-stats
```

Prefer a desktop app? Download the bundle for your platform, extract or mount it, and open CodexStats. The unsigned builds may prompt for confirmation on first launch. [Download for macOS, Windows, or Linux](https://github.com/vivek378521/codex-stats/releases/latest)

The report opens on **Summary**. Pick a tool or time range to see sessions, tokens, estimated cost, and the project that used the most tokens. Switch **Daily usage** between tokens, requests, and estimated cost. Pick a line or bar chart, then hover or use the arrow keys to inspect a day. **CSV** exports all three measures for the dates shown. The All Time chart covers up to 90 days while the totals include all recorded history. Estimates use recorded costs where available and model rates otherwise.

Run `codex-stats` again to refresh the report. The HTML file lives at `~/.cache/codex-stats/dashboard.html` by default. If a tool’s sessions are missing, open **Data sources** to see which paths were read.

## Explore and share

- **Graphs** shows how usage and spend change over time. **Stats** lets you look up a project, model, or session.
- **Token Wrapped** creates a shareable card of your all-time totals. **Export** saves report cards or opens a printable report.
- **Leaderboard** lets you publish aggregate totals under a chosen name. Run `codex-stats --calculate-total` and confirm in the local dialog to join. [View the leaderboard](https://codex-stats-leaderboard.vercel.app/leaderboard/)

For source paths, history limits, pricing, budgets, telemetry reports, and agent policy files, see the [dashboard reference](docs/usage.md).

## Development

[Contributor setup and tests](CONTRIBUTING.md) · [Roadmap](docs/roadmap.md) · [Changelog](CHANGELOG.md)
