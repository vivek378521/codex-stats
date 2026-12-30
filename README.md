# Agenting Desk

[Website](https://agenting.tech/desk) · [Leaderboard](https://agenting.tech/desk/leaderboard) · [Documentation](docs/usage.md) · [Releases](https://github.com/vivek378521/agenting-desk/releases)

Formerly **codex-stats**. Existing pipx users can keep running `pipx upgrade codex-stats` and launching `codex-stats`. Both commands use the same local data.

Plan tasks, launch local coding agents, review changes, and track usage and costs. Agenting Desk reads session history from Codex, Claude Code, OpenCode, Hermes, and DeepSeek Harness on your machine and opens your workspace in its own desktop window.

## Open the workspace

With Python 3.11 or newer and pipx, install once and launch from any directory.

```sh
pipx install agenting-desk
agenting-desk
```

After the first successful desktop launch, open **Agenting Desk** from Spotlight or Finder on macOS (`~/Applications`), the Start menu on Windows, or the applications menu on Linux. On macOS, drag the launcher from Finder to the Dock to pin it. The shortcut runs the installed command and follows pipx upgrades. Existing shortcuts are left intact. To recreate one, remove it and run `agenting-desk` again. After uninstalling, remove the shortcut manually.

The command opens a separate window and returns control to the terminal. On macOS it uses the system WebKit view through Python. No app bundle, signing certificate or developer tools are required. Windows uses WebView2. Linux installs the Qt backend and needs a graphical session.

Run `agenting-desk --browser` to open a browser tab explicitly, or `agenting-desk --snapshot` for an offline window. Run `pipx upgrade agenting-desk` for published updates. To install a development checkout, run `pipx install .` from the repository root in a fresh environment.

On macOS or Linux you can also use the installer.

```sh
curl -fsSL https://agenting.tech/desk/install.sh | bash
```

[Standalone bundles](https://github.com/vivek378521/agenting-desk/releases/latest) are another installation option. Unsigned builds may prompt for confirmation on first launch.

## Start your first task

On macOS or Linux, start in a trusted project directory with Codex, Claude Code or OpenCode installed and signed in. Windows supports session monitoring and usage reports. Launching interactive agents requires macOS or Linux.

Open **Agents → Home** and type a task, or choose a suggestion to get an editable draft. Check the project and agent, then press **Enter** to launch. Under **Options**, you can select a saved team or use a separate Git worktree. **Shift+Enter** adds a line. Choose **Save for later** for the backlog. Open a card to read the conversation alongside changes and team activity. On macOS and Linux you can close the window and run `agenting-desk` again to reconnect to running terminals. [Workspace guide](docs/usage.md#task-workspace)

For example, try `Find the slowest test in this project and explain why it is slow.` When the agent finishes, send a follow-up from the conversation or open **Terminal** for an interactive prompt. Keep secrets out of task descriptions because they can appear in process arguments.

**In progress** keeps conversations on the Board for 10 minutes after each reply. The badge changes from **Working** to **Ready for follow-up**. Adjust the **Follow-up window** to match your pace.

On **Board**, choose **Team** in the task launcher to assign a lead, workers and a reviewer across Codex, Claude Code and OpenCode. Start from a saved team, follow handoffs in a persistent Comms room and review the combined changes in a dedicated Git worktree. Use **＋ Add agent** to bring a teammate into an existing task. [Task teams and worktrees](docs/usage.md#task-teams)

Open the **Inbox** beside Search to review waiting agents and recent failures. In **Search**, enable conversation search to find messages, recorded file paths and tools across local agents. Under **Activity**, prepare an editable handoff before choosing another agent. [Local search and privacy](docs/usage.md#inbox-and-local-search)

Switch to **Canvas** for the agent graph or **List** for session history. Select **Catch up** to replay recent starts and updates. **Review input** opens a waiting session or a queue when several agents need you. Search and time are always visible. Open **Filters** for harness, project, status and session selection.

Select **Insights → Overview** for the usage summary. Review sessions that need attention, open a pinned project, or expand the weekly digest. Use **Search** (⌘K or Ctrl+K) to find sessions, projects, models, and commands. Combine terms like `notebook claude` to narrow results. Use ↑ and ↓ to navigate, Enter to open, and Esc to close. The live dashboard remembers your last view, pins, theme and session names across restarts.

Pick a tool or time range to see sessions, tokens, estimated cost, and the project that used the most tokens. Select a metric card to chart daily tokens, requests, sessions, or estimated cost. Pick a line or bar chart, then hover or use the arrow keys to inspect a day. **CSV** exports all four measures for the dates shown. The All Time chart covers up to 90 days while the totals include all recorded history. Estimates use recorded costs where available and model rates otherwise.

Expand **What changed?** findings to inspect project costs, cache reuse and sessions with heavy token use. **Settings** lets you choose the Overview layout.

Expand **Compare projects** when two or more projects have activity in the selected range. Pick a different project on either side to compare costs, requests, and edits. A dash means the agent has no edit tracking or there are no lines for a cost calculation.

**Activity** always covers the last 365 days in the selected agent scope. Each square represents a local date, shaded by session count. Select a day for token totals, use arrow keys to move, or press Home or End. Streaks count consecutive session days, with the current streak ending today.

The **monthly forecast** adds the past seven days’ average daily spend for each remaining day to calendar-month spend so far. It uses the configured monthly budget on Overview. Trying a different amount in the report leaves your configuration unchanged. The moon button toggles dark mode and saves the preference in your browser when storage is available.

Live totals and the daily chart update as session data arrives. Use Refresh to regenerate the complete report. The HTML file lives at `~/.cache/codex-stats/dashboard.html` by default. If a tool’s sessions are missing, open **Settings → Data sources** to see which paths were read.

## Explore and share

- **[Agents](docs/usage.md#canvas)** offers List, Board, and Canvas views. Canvas updates as local agents work. On macOS and Linux, use **＋ New agent** to launch interactive harness windows and minimize them to live cards. Choose two to four agents in the launcher to open tiled terminals in a shared Comms room. Follow recorded subagent links, spot input requests and inspect usage, tools and supported conversations. Use `agenting-desk --snapshot` for the offline report. [Architecture and test plan](docs/agent-canvas.md)
- **Insights → Analytics** charts usage, spending and request timing, with 30-day trends. **Compare agents and models** compares agents and models within a project, charts cache reuse, and projects monthly spend when you set a budget. Choose a day, week, month, year to date or all history. Preview cards in Share and save a PNG or a static GitHub README badge. [Sharing and presentation options](docs/usage.md#usage-insights)
- **[Projects](docs/usage.md#projects)** groups active agents, session history, model costs and monthly spending by working directory. Pin a project for quick access. See the share of tokens used by each model, search within a project, or sort sessions by cost, tokens, or recent activity.
- **Projects → History** searches projects, models, sessions and recorded request times.
- Open **Token Wrapped** beside **Insights** or from **Share**. It uses local rules to name your coding style based on streaks, tool mix, project focus and cache use. Agent Mix shows your top three coding tools by share of all tokens, even when a model name is missing or disguised. Expand the details for all tools and recognized model families. **Share** saves report cards or opens a printable report.
- **T3 Code** linkage is local and read-only. The dashboard checks `~/.t3/userdata/{state,statev2}.sqlite` (set `CODEX_STATS_T3_HOME` to the directory containing `userdata` to override). A link may come from an imported thread. Matching native logs take precedence by driver and session ID. V1 supplies links only. For unmatched V2 sessions with native IDs, only complete main-agent turn counts are included. T3-only sessions share a placeholder project and use the highest-token model for session-level estimates. Wrapped uses per-turn model counts when available.
- **Leaderboard** lets you publish aggregate totals under a chosen name. Run `agenting-desk --calculate-total` and confirm in the local dialog to join. Choose **Share** on a public row to make a rank card for X. [View the leaderboard](https://agenting.tech/desk/leaderboard)

For source paths, history limits, pricing, budgets, telemetry reports, and agent policy files, see the [dashboard reference](docs/usage.md).

## Development

[Contributor setup and tests](CONTRIBUTING.md) · [Roadmap](docs/roadmap.md) · [Changelog](CHANGELOG.md)
