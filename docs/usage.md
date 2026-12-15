# Dashboard reference

## Agent policies

`codex-stats` can turn repeated waste in a repository into concrete instructions for
coding agents. The dashboard shows a **Generate policy file** button in each project
panel; it opens the generated markdown in a preview where you can copy it or download a
new `AGENTS.codex-stats.md` or `CLAUDE.codex-stats.md` file. Existing instruction files
are never changed. The CLI can preview the same rules:

```bash
codex-stats --policy
```

That is a dry run. Add `--write` to create a new policy file, or use `--overwrite` to
explicitly update the managed `codex-stats` block inside an existing `AGENTS.md` or
`CLAUDE.md`. Existing manual instructions are preserved.

## Recent commits

When you run codex-stats in a Git repository, Graphs and Stats include a list of recent
commits. Expand a commit to see its sessions. Spend is approximate because sessions are
matched to the nearest commit by end time.

## Canvas

Run `codex-stats` and select **Canvas**, or run `codex-stats --live` to land there directly.
Look for **Live** in the toolbar. The command starts a private server on this machine,
opens the dashboard and returns control to the terminal. Close the dashboard to stop
monitoring after about a minute. Rerun the command if the worker has stopped.

- Filter by harness, project, status or time. **Today** is the initial range. Pick **All Time** to browse older sessions while the live index fills in.
- Pan, zoom, drag cards, collapse projects and use the minimap. **Fit** reframes the view. **Auto layout** resets placement and can be undone. Layout and filters are saved locally.
- Choose **Latest activity** to inspect an update or **Needs you** for an outstanding request. Answer in the original harness. Silence or a successful tool call alone cannot establish completion.
- Follow recorded parent links in Codex, nested Claude Code logs and supported OpenCode databases. Missing evidence produces **Unknown**. See [source capabilities](agent-canvas.md#source-adapters).
- Select a card for usage, recent tool outcomes and errors. **Conversation** loads private text on demand for Codex, Claude Code and DeepSeek Harness. Keep it closed when recording a demo with real sessions.

The saved HTML and `codex-stats --snapshot` work offline. Their Canvas data excludes
message bodies, prompt-derived task titles and raw tool arguments. Other dashboard tabs
reflect the last report run. Rerun the command to update those tabs. If the local server
cannot start, the command opens the saved report. During a lost connection, Canvas keeps
the last updates visible and tries to reconnect. See the [architecture and test plan](agent-canvas.md).

## Data sources

| Tool | Location | Notes |
| --- | --- | --- |
| Codex | `~/.codex` | `state_5.sqlite` + rollout JSONL, including git branch |
| OpenCode | `~/.local/share/opencode/opencode.db` | recorded cost + tokens per session |
| Claude Code | `~/.claude/projects/**/*.jsonl` | per-project transcripts, including git branch |
| Hermes | `~/.hermes/state.db` | recorded cost + tokens per session |
| DeepSeek Harness | `~/.dsh/sessions` | zstd JSONL event logs: tokens, tool calls, file edits |

Override locations with `CODEX_HOME`, `CODEX_STATS_OPENCODE_HOME`,
`CODEX_STATS_CLAUDE_PROJECTS_DIR`, `CODEX_STATS_HERMES_HOME`, and
`CODEX_STATS_DSH_HOME`.

Each source reads its 2,000 most recent sessions by default. Set
`CODEX_STATS_MAX_SESSIONS=N` to change the cap, or `0` to read everything. Parsed
sessions are cached under the dashboard cache directory and re-read when a source
changes.

## Telemetry disclosure

The dashboard's **Telemetry and privacy** panel is collapsed by default. It shows, for
each harness, its default behavior, destinations, data categories, whether prompts or
code are included, the exact opt-out, and caveats. Curated claims link to vendor docs,
vendor source, or independent source review and carry a review date; the local settings
underneath are read from this machine only and take precedence. Use the panel's buttons
to download the report as JSON or Markdown.

You can also write both files from the terminal:

```bash
codex-stats --telemetry-report
```

They land in `~/.cache/codex-stats/telemetry-report.json` and `telemetry-report.md`, and
the command prints a short summary. **`codex-stats` never uploads this report anywhere.**
For Claude Code, the panel reports event and field *names* from locally queued
failed-send telemetry files; IDs, hashes, device IDs, and session IDs are excluded.

## Cost

Summary compares the selected day, week, or month with the preceding period for the same
tool selection. Expand the project name to see its sessions, tokens, and estimated cost
in both periods. Individual projects can move in opposite directions, so a single
project’s change can exceed the overall change. The comparison appears when both
periods have sessions and the difference is visible to the cent.

Cost is estimated per token component (fresh input, cache reads, cache writes, output)
using the December 11, 2026 snapshot. Estimates use standard short-context text rates,
the shorter cache-write duration where applicable, and DeepSeek off-peak rates. Longer
prompts, peak pricing, and cache storage can change the actual charge. Positive costs
recorded by OpenCode and Hermes take precedence. The dashboard and `--calculate-total`
use the same pricing. [OpenAI](https://developers.openai.com/api/docs/pricing) ·
[Anthropic](https://platform.claude.com/docs/en/about-claude/pricing) ·
[DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/) ·
[Google](https://ai.google.dev/gemini-api/docs/pricing)

Update
rates or set a monthly budget in `~/.config/codex-stats/config.toml`:

```toml
[pricing.model_usd_per_1k_tokens.gpt-5.4]
input = 0.0025
cached_read = 0.00025
cache_write = 0.0
output = 0.015

[budget]
monthly_limit_usd = 120.0
warn_at_ratio = 0.9
```

Unidentified models use a labeled mid-tier fallback rather than a flat rate.

## Leaderboard

The website runner installs codex-stats if needed and opens the dashboard with a **Submit to Leaderboard** button. Publishing requires a name and confirmation. Run `codex-stats --calculate-total` to open the publish dialog directly. Use `codex-stats --install-helper` to register the optional website URL handler.

The submit button is available by default. Confirming publishes your all-time totals (tokens, requests, sessions, estimated cost, and per-CLI token
share) under a username you choose. Prompts, file names, project names, and models stay
local; a submission timestamp is sent only for replay protection. Use
`CODEX_STATS_DISABLE_LEADERBOARD=1` to hard-disable it,
or `CODEX_STATS_LEADERBOARD_URL` to point at your own server.

Each machine keeps one row. `codex-stats` stores an opaque per-machine device id in
`~/.config/codex-stats/device-id` (or `$XDG_CONFIG_HOME/codex-stats/device-id`) so changing
networks or interfaces does not create duplicate entries; submitting again with a new name
renames that row. Set `CODEX_STATS_DEVICE_ID` (32 hex characters) to override the id.

## Notes

- Projects are identified by working directory, not folder name alone.
- Branches are grouped per repository; a branch idle for 14 days is flagged as quiet.
- Outcomes are conservative: "verified" requires a successful test, lint, typecheck, or
  build after the final edit. Unsupported signals stay unclassified.
- Waste and per-line costs are labeled estimates, not invoices.
- When history is truncated, the dashboard says so rather than reporting a partial
  history as complete.
