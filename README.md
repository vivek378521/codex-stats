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

Already using pipx? Run `pipx upgrade codex-stats` to get Agent Canvas, then run `codex-stats` to open it directly.

Prefer a desktop app? Download the bundle for your platform, extract or mount it, and open CodexStats. The unsigned builds may prompt for confirmation on first launch. [Download for macOS, Windows, or Linux](https://github.com/vivek378521/codex-stats/releases/latest)

The live report opens on **Agents**. Select **Catch up** to replay recent starts and updates. **Review input** opens a waiting session or a queue when several agents need you. Search and time are always visible. Open **Filters** for harness, project, status and session selection.

Select **Insights → Overview** for the usage summary. Review sessions that need attention, open a pinned project, or expand the weekly digest. Use **Search** (⌘K or Ctrl+K) to find sessions, projects, models, and commands. Combine terms like `notebook claude` to narrow results. Use ↑ and ↓ to navigate, Enter to open, and Esc to close. The live dashboard remembers your last view, pins, theme and session names across restarts.

Pick a tool or time range to see sessions, tokens, estimated cost, and the project that used the most tokens. Select a metric card to chart daily tokens, requests, sessions, or estimated cost. Pick a line or bar chart, then hover or use the arrow keys to inspect a day. **CSV** exports all four measures for the dates shown. The All Time chart covers up to 90 days while the totals include all recorded history. Estimates use recorded costs where available and model rates otherwise.

Expand **What changed?** findings to inspect project costs, cache reuse and sessions with heavy token use. **Settings** lets you choose the Overview layout.

Expand **Compare projects** when two or more projects have activity in the selected range. Pick a different project on either side to compare costs, requests, and edits. A dash means the agent has no edit tracking or there are no lines for a cost calculation.

**Activity** always covers the last 365 days in the selected agent scope. Each square represents a local date, shaded by session count. Select a day for token totals, use arrow keys to move, or press Home or End. Streaks count consecutive session days, with the current streak ending today.

The **monthly forecast** adds the past seven days’ average daily spend for each remaining day to calendar-month spend so far. It uses the configured monthly budget on Overview. Trying a different amount in the report leaves your configuration unchanged. The moon button toggles dark mode and saves the preference in your browser when storage is available.

Live totals and the daily chart update as session data arrives. Use Refresh to regenerate the complete report or run `codex-stats` again. The HTML file lives at `~/.cache/codex-stats/dashboard.html` by default. If a tool’s sessions are missing, open **Settings → Data sources** to see which paths were read.

## Explore and share

- **[Agents](docs/usage.md#canvas)** offers List, Board, and Canvas views. Canvas updates as local agents work. On macOS and Linux, use **＋ New agent** to launch interactive harness windows and minimize them to live cards. Choose two to four agents in the launcher to open tiled terminals in a shared Comms room. Follow recorded subagent links, spot input requests and inspect usage, tools and supported conversations. Use `codex-stats --snapshot` for the offline report. [Architecture and test plan](docs/agent-canvas.md)
- **Insights → Analytics** charts usage, spending and request timing, with 30-day trends. **Compare agents and models** compares agents and models within a project, charts cache reuse, and projects monthly spend when you set a budget. Choose a day, week, month, year to date or all history. Preview cards in Share and save a PNG or a static GitHub README badge. [Sharing and presentation options](docs/usage.md#usage-insights)
- **[Projects](docs/usage.md#projects)** groups active agents, session history, model costs and monthly spending by working directory. Pin a project for quick access. See the share of tokens used by each model, search within a project, or sort sessions by cost, tokens, or recent activity.
- **Projects → History** searches projects, models, sessions and recorded request times.
- Open **Token Wrapped** beside **Insights** or from **Share**. It uses local rules to name your coding style based on streaks, tool mix, project focus and cache use. Agent Mix shows your top three coding tools by share of all tokens, even when a model name is missing or disguised. Expand the details for all tools and recognized model families. **Share** saves report cards or opens a printable report.
- **T3 Code** linkage is local and read-only. The dashboard checks `~/.t3/userdata/{state,statev2}.sqlite` (set `CODEX_STATS_T3_HOME` to the directory containing `userdata` to override). A link may come from an imported thread. Matching native logs take precedence by driver and session ID. V1 supplies links only. For unmatched V2 sessions with native IDs, only complete main-agent turn counts are included. T3-only sessions share a placeholder project and use the highest-token model for session-level estimates. Wrapped uses per-turn model counts when available.
- **Leaderboard** lets you publish aggregate totals under a chosen name. Run `codex-stats --calculate-total` and confirm in the local dialog to join. Choose **Share** on a public row to make a rank card for X. [View the leaderboard](https://codex-stats-leaderboard.vercel.app/leaderboard/)

For source paths, history limits, pricing, budgets, telemetry reports, and agent policy files, see the [dashboard reference](docs/usage.md).

## Development

[Contributor setup and tests](CONTRIBUTING.md) · [Roadmap](docs/roadmap.md) · [Changelog](CHANGELOG.md)
