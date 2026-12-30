# Dashboard reference

## Insights and shortcuts

Use H for Insights → Overview, C for Agents, P for Projects, G for Insights → Analytics and S for Projects → History outside text fields. Open Search with ⌘K or Ctrl+K. Search matches session metadata, including agent, model, status and project. Combine terms from different fields, use the arrow keys to choose a match, and press Enter to open it. Escape closes the inspector.

The Overview summary describes sessions started today across all agents. Only pending input requests open an alert. Hover over the status indicator to see the latest session timestamp. The tool and period selectors control the usage report below it. After live indexing finishes, the headline metrics and daily chart follow incoming session updates. Refresh rebuilds the full report, including export cards, project mix and historical comparisons. Use Settings → Overview layout to choose Advanced, Simple or Metrics only.

Session names use recorded titles or the first suitable line of the initial request when available. In the inspector, choose Rename session to set a local name. Enter an empty name to restore the original. The source transcript stays unchanged. The inspector shows the last measured input size as a percentage only when the same usage event reports a valid context limit. A recorded compaction clears the reading until new measurements arrive.

When available, expand Usage recommendations for the last seven days. Suggestions flag sessions using over three times the average tokens, three or more tool errors, and projects with under 20% cache reuse across at least 100,000 reported input tokens. Working sessions at 85% context or above also appear. These are clues to investigate. They do not automatically stop work or switch models.

Expand Weekly digest to compare sessions started today and the preceding six local dates with the previous seven days. Check which session used the most tokens and compare reported cache reuse where available. Partial cost totals omit unpriced sessions. The digest stays in the dashboard.

Choose the monitor icon in the navigation bar to see session counts across views. The arrow opens a separate browser window with counts only. Allow pop-ups for this dashboard to detach it. Keep the dashboard open while monitoring.

## Projects

Select a working directory or open it from an inspector heading. Pin project moves it up the list and into the Overview shortcuts. The detail pane shows active agents, recent sessions, monthly estimates grouped by session start, and costs by model. Policy previews are available for projects with a generated policy. Recent commits link to History for the report repository when available.

The live server saves pins, session names, last view, monitor preference, theme, layout choice and launch presets in `preferences.json` beside the cached dashboard, so they survive port changes. Presets include the directory path. Keep this file private. Offline reports use browser storage. The default command always opens Agents.

## Agent policies

`agenting-desk` can turn repeated waste in a repository into concrete instructions for
coding agents. The dashboard shows a **Generate policy file** button in each project
panel; it opens the generated markdown in a preview where you can copy it or download a
new `AGENTS.codex-stats.md` or `CLAUDE.codex-stats.md` file. Existing instruction files
are never changed. The CLI can preview the same rules:

```bash
agenting-desk --policy
```

That is a dry run. Add `--write` to create a new policy file, or use `--overwrite` to
explicitly update the managed `codex-stats` block inside an existing `AGENTS.md` or
`CLAUDE.md`. Existing manual instructions are preserved.

## Recent commits

When you run agenting-desk in a Git repository, Analytics and History include a list of recent
commits. Expand a commit to see its sessions. Spend is approximate because sessions are
matched to the nearest commit by end time.

## History

Search by project, model or session. Expand **Individual requests** for Codex and Claude Code request numbers and local timestamps, grouped by session. The selected range applies to session starts. The index stores no prompt text. Use **Show more** for another 50 matches. Sessions with only aggregate counts remain in the tables.

## Canvas

The summary covers all matching sessions, including those on other pages. Costs cover their full recorded usage. Select the highest-cost project label to inspect the individual session behind it. **Review input** opens a pending session or the queue. Repeated calls and failures have separate inspection links. A shared-files warning opens the first Comms room reporting an overlap. Check the room before assuming edits conflict.

**Catch up** shows up to 30 recent session starts and latest updates in recorded order. Play, scrub, or select a timeline bar, then open the session for details. Live Agents saves a timestamp in browser storage when you leave the view or hide the tab. When matching events fall between that timestamp and your return, **While you were away** limits playback to that interval. Changing browsers or local server ports can reset this marker. The replay uses the available snapshot and can miss intermediate changes. Select **Tools** in a session for detailed call history.

Press **F** in Canvas to hide navigation, filters, summary and minimap. Use **Exit focus** or press F again to bring them back. **◎** on a card isolates that agent and its recorded descendants across your indexed sessions. **Show all agents** restores your filters. Escape closes the inspector first, then exits the branch and focus views.

Hover over a session to highlight its tree. Arrows point from parent to child. Dashed purple links identify Guardian reviews. When at least two subagents in a branch have ended their turns, Canvas groups them under their parent. Select the subagent count to expand or collapse them. Working, waiting, repeating, failed and unknown sessions stay visible along with their ancestors. Grouping only applies within the current project or room on the displayed page.

Use the frame icon beside a project name to fit that project. **Follow** pans to active sessions in live Canvas. On wide screens, resize the inspector by dragging its left edge or focusing the separator and pressing the left or right arrow key. **Reset view** restores today's unfiltered layout and clears manual placement. **Auto layout** keeps your filters.

In the standard view, search and time stay visible. Open **Filters** to select a harness, project, status or individual session.

In Agents, use List for project groups, Board for status columns or Canvas for the relationship graph. Completed sessions start collapsed in List and appear in the Turn ended column on Board. On narrow screens, Canvas stacks sessions vertically and keeps desktop positions saved. These views share filters and paging. Time filters use last activity, falling back to creation time. Yesterday, This week and Last week use local calendar days with Monday as the first day of the week. The Analytics comparison dialog has the same calendar presets based on session start.

The attention queue and browser notifications cover pending input requests only. Long sessions stay under Working. Repeated calls and failures keep their own status labels in Agents.

The tree estimate includes the selected session and linked descendants across all pages in the snapshot. A partial estimate omits unpriced sessions. Open **Tools → Session replay** to scrub through recorded starts, requests and latest states. Events advance at equal intervals. Missing links or timestamps limit what can be replayed.

Run `agenting-desk` to open **Agents** in the desktop window. Use `agenting-desk --browser` for a browser tab.
Look for **Live** in the toolbar. The command starts a private server on this machine,
opens the dashboard and returns control to the terminal. Once all terminal processes have exited, closing the dashboard stops
monitoring after about a minute. Rerun the command if the worker has stopped.

- Filter by harness, project, status or time. **Today** is the initial range. Pick **All Time** to browse older sessions while the live index fills in.
- Pan, zoom, drag cards, collapse projects and use the minimap. **Fit** reframes the view. **Auto layout** resets placement and can be undone. Layout and filters are saved locally.
- A purple **↻ Repeating** badge appears after ten consecutive calls to the same tool with matching arguments in an active Codex, Claude Code or DeepSeek Harness turn. The count appears beside the tool. Repetition can be intentional polling. Check the results before intervening. New input, a new turn or a different call resets the count.
- Above 500 matches, use **Session range** to move between pages. Search, filters and the attention queue span the full history. Project counts and graph edges reflect the current page. Use the inspector to follow a parent or child on another page.
- Choose **Latest activity** to inspect an update or **Needs you** for an outstanding request. Answer in the original harness. Silence or a successful tool call alone cannot establish completion.
- Follow recorded parent links in Codex, nested Claude Code logs and supported OpenCode databases. Missing evidence produces **Unknown**. See [source capabilities](agent-canvas.md#source-adapters).
- Select a card for usage, recent tool outcomes and errors. **Conversation** loads private text on demand for Codex, Claude Code and DeepSeek Harness. Keep it closed when recording a demo with real sessions.

### Inbox and local search

Open the inbox beside Search for pending requests and the last 24 hours of interruptions, failures and repeating tools. Opening a row marks that update read. The request remains until its state changes. Use **Mark unread** to revisit it. Use **⌘/Ctrl Shift U** to open the next unread request. Handle permissions in the original terminal. Desktop notifications depend on OS and browser support and only work while connected.

Open **⌘/Ctrl K** and enable **Search inside conversations, files and tools**. In live mode, SQLite FTS5 indexes visible user and assistant messages, recorded edit paths, tool names, verbs and outcomes in batches. It searches word prefixes in one entry, returning up to 30 matching sessions. Select a message result to see that point in the conversation. This can surface sensitive text. It does not search hidden reasoning, raw command arguments, arbitrary repository contents or complete terminal output.

Use **Local search settings** to exclude projects before searching or to clear the index. The index lives in worker memory. Its SQLite database is capped at 256 MiB. Exclude large projects if it fills. Ending the worker discards the index. Project exclusions and read markers live in local preferences. Clearing the index leaves the original agent logs intact.

### Task workspace

New live workspaces open on **Agents → Home**. The dashboard remembers your last agent view. Home puts requests for attention and reviews first, followed by active work, conversations between turns, saved tasks and recent conversations. Use the status buttons to focus on one group. Select **Reply** to send a follow-up directly from Home for a supported terminal that has finished responding. Select a title to open it. Each group shows up to four items until you expand it or search.

Press **/** to focus the task box. Type a task or choose a starter prompt to edit. The unfinished task and its settings stay in memory when you switch agent views or open a conversation. Reloading clears the draft. Select the folder name to search known projects, browse folders, or paste a full path. Check the project and agent before pressing **Enter**. After returning to Home, **Continue** reopens the last conversation you viewed in this window. Use **Options** for saved teams and Git worktrees. **Save for later** adds the task to the Board backlog. Switch to **Agents → Board** for the full columns and follow-up settings. Static reports retain the session board and exclude private workspace tasks.

**Options** includes installed agent and sign-in checks, a model override, a local editor picker and prompt templates. Save a template to reuse task instructions such as a project's test command. Templates are stored in plain text in local preferences. Successful quick launches remember the agent, model and worktree choice per directory. Keep secrets out of task instructions because they can appear in process arguments.

Drop up to five files into the task box or paste an image. Each file must be at most 5 MB. The app saves a private copy under `attachments` beside the dashboard and inserts its path into the draft. Removing the path from the draft leaves the file in that folder. Remove unused copies there. Whether a launched agent can read or interpret a file depends on its permissions and capabilities.

**Since your last visit** summarizes recorded changes when you return to Home after at least 30 seconds. **Continue** reopens the previous item. **Resume** opens the agent launcher for eligible sessions. Check the directory and confirm before launching. The app never restarts an agent just because you reopened Home.

| Shortcut | Action |
| --- | --- |
| / | Focus the task box |
| ⌘/Ctrl N | Open the new task dialog on Home or Board |
| Enter or ⌘/Ctrl Enter | Launch from the task box |
| Shift Enter | Insert a line |
| Space | Preview a focused task or session title |
| Esc | Return from an open task when focus is outside an input |
| ⌘/Ctrl Shift R | Reopen the last available item from Home or Board |

Open a card title to see the conversation. Task cards have **Changes** and **Activity** tabs, plus **Team** for team runs. Select a role to switch agents. The live workspace reads available conversation text on demand from Codex, Claude Code, OpenCode, Hermes and DeepSeek Harness. A managed Codex, Claude Code or OpenCode terminal can receive a single-line follow-up after a completed turn. Use **Terminal** for approvals or when the status is unclear. External sessions offer controls only where supported. Choose **Focus** to hide the side pane.

On **Activity**, review available tool and check results. Choose **Prepare handoff** to draft a new task from the title, recorded branch, edits and failed tools. Select any of the latest six visible messages to append excerpts. Remove private details before **Save and choose agent**. This saves a local task and opens the launcher. The selected provider can receive the brief when you launch it.

**In progress** keeps a conversation in one place during a back-and-forth exchange. A **Working** badge means the agent is executing. **Ready for follow-up** means the latest turn has ended. A new message updates the same card. Requests for input, repeated calls and failed turns go to **Needs me** immediately.

The **Follow-up window** defaults to 10 minutes. Choose 5, 10, 30 or 60 minutes, or **Off** for immediate transitions. The setting applies across all five harnesses and survives restarts. After a quiet interval, an external conversation moves to **Recent**, while a completed solo Board run moves to **Review**. Explicit endings and archives skip the interval. Team handoffs still use the configured roles.

**No recent signal** means a running signal went quiet for two minutes. **Status unconfirmed** means there is insufficient evidence. Neither indicates completion. **Recent** covers the past 24 hours and idle terminals. Use **Mark done** on an inactive conversation to archive it immediately. The next turn brings it back automatically. Older conversations stay available in List and Canvas.

1. Select **New task** and enter the instructions. **Add to backlog** saves them locally. **Save & launch** opens the launcher immediately. You can also choose **Start** on a saved task.
2. On macOS or Linux, select Codex, Claude Code or OpenCode and confirm a trusted project directory. The launcher passes the instructions as a command-line argument, which may be visible to other local processes. Keep secrets out of the brief. Enable **Create Git worktree** to start an independent branch at HEAD.
3. Watch **In progress** and **Needs me**. Open **Terminal** for prompts and follow-ups. A failed, repeating or unavailable run also needs attention. The board includes other active top-level sessions. Use **List** or **Canvas** to browse their history.
4. When the agent reports completion, check **Review**. Git status lists untracked paths. The diff shows tracked changes across the checkout, including staged changes and edits by other people or agents. Isolated tasks and shared checkouts that started clean compare against their starting commit. Other shared checkouts compare against HEAD. Each preview is capped at 200 KB. **Refresh diff** reads the repository again.
5. **Mark done** moves the card to **Done** without committing, changing files or stopping an agent. Use **Undo** within 12 seconds or reopen it from Done. Use **New task from this** to copy the instructions into a separate task.

A launch in an occupied checkout offers a warning. Cancel and use a new worktree to isolate tracked files. Home flags shared edit paths reported by active sessions. Treat these as clues. Some agents omit file events, and a shared checkout cannot prove who made a change.

Select changed lines to draft comments in the Git preview. Copy the comments or use **Request changes** when a connected agent is ready for a follow-up. Review the selected role before sending. VS Code and Cursor require their command-line launchers on PATH.

Task instructions, launch details and session links are stored in `tasks.sqlite3` beside the local dashboard. Delete unwanted backlog or finished tasks from their details. Terminal output and Git previews are excluded from the task database. If a terminal disappears before a recorded session can be linked, check the repository and session history before starting a replacement.

### Task teams

Choose **New task → Save & launch → Team**. Select a trusted repository and a lead harness. Use Feature, Debug, Review or Release to fill the role list. You can change responsibilities, select a different installed harness for each role and save the team in local preferences. The model field applies to the lead. Other roles use their harness defaults.

**Launch lead** authorizes a staged run. The lead receives the task and a request to plan without editing. It calls `task_handoff` with a summary and one assignment per worker. The server starts the configured workers in parallel. Once all workers hand off, a separate reviewer receives their reports and the same working tree. The reviewer is asked to inspect without editing. Harness permissions still apply. Instructions about roles are prompts, not filesystem access controls. Each launch can incur provider charges.

Select the card to see assignments, reports, activity, terminal controls and the combined Git preview. The task enters **Review** after the reviewer hands off. Use **Manual handoff** if a role finishes without calling the tool. Verify the agent has stopped editing, then enter its summary and any required assignments. **Retry queued roles** retries failed launches. **Mark done** archives the card and blocks further automatic handoffs until reopening. It leaves all terminals and worktrees intact.

- **＋ Add agent** launches another role for a running task, including a solo task. The new agent receives the brief, responsibility and prior reports. It joins the linked room or creates a task room with the original terminal. Use the recipient menu to message one agent or everyone. Open **Comms** to pause sharing or manage membership.
- **Create Git worktree** defaults on for teams. Each task gets one branch under `workspace/` and a checkout under `~/.local/share/codex-stats/worktrees/`. Uncommitted local changes and untracked files stay in the original checkout. All roles on the same task share files. Overlap warnings depend on reported paths and do not lock files. Review and integrate changes using Git. Deleting a task leaves the branch and worktree in place.
- **Task rooms** created by the team launcher or **Connect task room** store their last 100 messages, membership and status in the local task database. This includes direct messages. Deleting the room clears its room history. Role summaries stay with the task until you delete it. Ordinary Comms rooms selected manually for a solo launch remain temporary. Restarting the server restores saved records without relaunching processes.

### Interactive agent windows

Select New agent from Overview, Agents or a project in a live report. Check the directory before launching. Save preset stores the harness, directory and model locally. Selecting a preset fills the form for review. Remove it with ×.

For inactive top-level sessions with a supported session ID and an existing project directory, open the inspector and choose Resume session. Check the directory and confirm in the launcher. This uses the installed harness and requires the original local session and folder to still exist. Close any existing linked terminal first.

On macOS or Linux, choose **＋ New agent** in live Canvas. Pick an installed harness, browse to a trusted project directory, and launch. Codex, Claude Code, OpenCode and Hermes accept a model ID or the harness default. Suggestions come from recorded sessions and may include unavailable models. For OpenCode use `provider/model`. DeepSeek Harness uses its own model settings. Codex and Claude Code report sign-in status when available. Other providers handle authentication inside the harness.

For a standalone **New agent** group launch, choose two to four agents in **Agents to launch**. All use the same harness, model and folder. Choose an existing room or leave Comms unset to create one. The launcher opens tiled terminals and posts any shared brief to the room after all launches succeed. Everyone in that room can read it. Ask the agents to check Comms and agree on responsibilities. Posting a brief does not type into a terminal or submit a task automatically. If a launch fails partway through, check **Terminals** for agents already running before retrying.

Type in the embedded terminal just as you would in the CLI. The harness controls permissions, approvals, steering and interrupt keys. Drag the title bar, resize from the corner, maximize with **⛶**, or choose **Tile** with multiple windows open. **×** minimizes a window to its terminal card. Click the running agent’s card or **Open terminal** to restore the live terminal and give it instructions. Use ↗ for usage and tool details. The card shows token counts once Canvas links a recorded session. After the terminal exits, clicking the recorded card opens its inspector. Use the **Terminals** menu to find running windows hidden by filters or dismiss exited processes.

Claude Code gets a session ID at launch. For other harnesses Canvas looks for a single new top-level session from the same harness and project created since launch. Concurrent launches in the same folder can make matching ambiguous or inaccurate. Check the terminal before sending input. Canvas can also steer an external Codex thread when the local Codex daemon reports that it owns the active turn. Other external sessions remain read-only.

### Comms rooms

In live Canvas, right-click a session card, enter a room name and choose **Create Comms**. Drag another card into the frame to join, or drag it out to leave. Move the frame by its header. Open **Comms** beside the view controls to find rooms, add a session by name, send a message or pause sharing. Open **⋯** on the frame or in the room panel to rename, pause sharing, remove all members or delete the room. Removing everyone keeps the message history. Deleting the room clears it. Both actions leave terminals running.

Choose **+ Add agent** on a frame or select a room when launching or resuming an agent. Canvas prepares Comms at launch, so you can also drag a running agent into a room later. Codex, Claude Code, OpenCode and DeepSeek Harness use a process-specific MCP connection. DeepSeek Harness runs one task using the headless profile. Type your task, press Enter, then Ctrl+D to submit. Hermes receives a temporary local command through its ephemeral prompt and needs a local shell with Python 3. The terminal has no access to room data until you join. Leaving revokes further access. **Awaiting MCP** means the harness has yet to list the tools. **Observe only** sessions share their title and latest activity but cannot exchange messages. To enable messaging for an eligible older session, select **Resume in room** under its activity and confirm the launch.

Choose **Copy check-in prompt** and paste it into an agent’s terminal to check what it can see. **Last check** shows when that agent fetched room activity. A retrieval count under your message records how many distinct agents fetched it. It does not imply they took action. Agents can check recent work with `comms_read`, share tasks and file paths with `comms_status`, and post relevant handoffs with `comms_send`. Matching reported file paths trigger a warning. Messages wait for the agent to check Comms and never write into its terminal. The dashboard owner sees all messages, including direct messages. Only group trusted sessions together. Ordinary rooms keep up to 100 messages in memory until deletion or shutdown. [Task rooms](#task-teams) save them locally. A harness may record its own tool calls.

### Steering an existing Codex thread

Open its card and choose **Conversation**. The inspector checks the local Codex connection while open. During an active turn, type a correction and select **Send instruction**. Canvas sends it once to the displayed thread and turn. If the turn changes, check the conversation before submitting a new instruction. **Turn ended** describes the last recorded turn. **Connected · Idle** means Codex still has the thread loaded. Start a new turn in the original app when idle.

Conversation reads visible user and assistant text from the local log. The latest 30 messages appear first. Use **Older messages** to review history and **Latest messages** to resume following new replies. The text of each message is limited to 4,000 characters.

Red cards flag likely prompts. Click **need input** to cycle through them. **Sound** and **Enable alerts** are optional. Terminal states use text on the current screen, so prompts can be missed and ordinary text can trigger an alert. Verify the request in the terminal before responding.

On macOS and Linux, close the window and run `agenting-desk` again to reconnect to the same local workspace while terminals are running. **End session** stops a process after confirmation. Once all terminals exit, the worker can shut down after about a minute without a connected view. Saved tasks survive a restart. Running processes and scrollback do not survive a reboot. Each worker supports 12 terminals and keeps up to 1 MiB of recent output per terminal in memory. Use **Refresh** to regenerate the full usage report.

The saved HTML and `agenting-desk --snapshot` work offline. Their Canvas data excludes
message bodies, prompt-derived task titles and raw tool arguments. Other dashboard tabs
reflect the last report run. Rerun the command to update those tabs. If the local server
cannot start, the command opens the saved report. During a lost connection, Canvas keeps
the last updates visible and tries to reconnect. See the [architecture and test plan](agent-canvas.md).

### Export a session locally

In the live workspace, open a recorded session in **Agents → List** or **Canvas**. In the inspector, expand **Export session** and click **Save session folder**. Each export creates a new dated folder under `~/Downloads/Agenting Desk/`. The inspector shows its full path. An active session can change during an export. Export again after completion for final totals.

- `summary.txt` lists the session, model, requests, token total and cost.
- `conversation.txt` contains visible user and assistant messages without the inspector’s page or length limits.
- `usage.csv` contains session totals. Empty cells indicate missing measurements. Cached reads and reasoning can overlap other token counts.
- `session.json` contains timestamps, model and context details, and indexed file edits when available.
- `tools.jsonl` contains one record per indexed tool call, including its status and duration when available.

**Include raw logs** is off by default. It adds the source JSONL log for Codex, Claude Code or DeepSeek Harness, preserving compression. For OpenCode and Hermes it exports only the selected session’s message and part rows as JSONL. It never copies the shared database. Exports can contain private text and file paths. Raw logs can also include secrets, source code and tool output. Review files before sharing. Exports do not include separate child sessions or a copy of your project.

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

The **Settings → Telemetry and privacy** panel is collapsed by default. It shows, for
each harness, its default behavior, destinations, data categories, whether prompts or
code are included, the exact opt-out, and caveats. Curated claims link to vendor docs,
vendor source, or independent source review and carry a review date; the local settings
underneath are read from this machine only and take precedence. Use the panel's buttons
to download the report as JSON or Markdown.

You can also write both files from the terminal:

```bash
agenting-desk --telemetry-report
```

They land in `~/.cache/codex-stats/telemetry-report.json` and `telemetry-report.md`, and
the command prints a short summary. **`agenting-desk` never uploads this report anywhere.**
For Claude Code, the panel reports event and field *names* from locally queued
failed-send telemetry files; IDs, hashes, device IDs, and session IDs are excluded.

## Cost

**What changed?** highlights shifts in cache reuse of at least one percentage point. When the three largest sessions account for at least 40% of tokens and there are more than three sessions, expand the finding to inspect their totals. **Usage highlights** covers concentration without a prior period. A projected monthly overrun links to the calendar-month forecast.

Overview compares the selected day, week, or month with the preceding period for the same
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

The website runner installs agenting-desk if needed and opens the dashboard with a **Submit to Leaderboard** button. Publishing requires a name and confirmation. Run `agenting-desk --calculate-total` to open the publish dialog directly. Use `agenting-desk --install-helper` to register the optional website URL handler.

The submit button is available by default. Confirming publishes your all-time totals (tokens, requests, sessions, estimated cost, and per-CLI token
share) under a username you choose. Prompts, file names, project names, and models stay
local; a submission timestamp is sent only for replay protection. Use
`CODEX_STATS_DISABLE_LEADERBOARD=1` to hard-disable it,
or `CODEX_STATS_LEADERBOARD_URL` to point at your own server.

Each machine keeps one row. `agenting-desk` stores an opaque per-machine device id in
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

## Usage insights

In **Analytics**, select a day in the bar chart to inspect its largest session. Use the left and right arrow keys to move through days. Top projects shows the selected agent’s token use for the period. All Time shows the latest 90 days in this panel. Select a project to see its full history. Use **Jump to section** in Analytics and History to go directly to a report section.

When request timestamps are available, the selected day also shows a request timeline. Each mark represents one or more requests in a 15-minute interval. Use the timeline date picker to inspect requests outside the chart period. Overlap counts distinct sessions with requests in the same interval. It cannot establish simultaneous execution. The 30-day section includes the busiest recorded request hour, mean recorded session span, mean cost for priced ended sessions when fully priced, tool failure rate and leading projects when data is available.

Open **Analytics → Compare agents and models**. The comparison starts with the dashboard period and covers all agents. You can then change its period and project independently. A numbered suffix distinguishes workspaces with matching names. **Share** opens card, badge, and export options. **Settings** contains the saved Overview layout and data source diagnostics.

- The day and week views cover sessions started today or in the last seven calendar days. The current day can be incomplete. Comparison periods immediately precede the selected range.
- Cost per editing session divides spend on sessions with recorded file edits by their count. Task mix and differences in event recording can change the result. A missing rate or a missing breakdown for a token total suppresses the cost estimate unless a recorded cost is available.
- The cache chart covers up to 30 active days with known input and cache counts. Hover for daily values. The headline weights the entire selected period by input tokens.
- Set a monthly budget to see a calendar-month forecast under **All projects**. It extrapolates average spend through today, including the partial current day. History limits can understate spend. Edit pricing in config.toml to override the bundled rates.
- **Refresh** rebuilds the live report from local sources. It reloads the page and clears in-memory alert and activity state. The saved HTML stays unchanged. Rerun the command to regenerate the offline file or restart live monitoring with new pricing.

To try an updated local rate table, run `CODEX_STATS_PRICING_FILE=/absolute/path/rates.toml agenting-desk`. This replaces the pricing section for that process using the same TOML format. Budgets still come from the normal configuration. No prices are fetched over the network.

### Share a report

Run `agenting-desk --private` before a screen recording to open a separate offline dashboard with aliases for sessions, models, files and projects. Its exports use the same aliases. It omits conversations, Git metadata, private tool arguments, policy files, telemetry and leaderboard submission. Tool calls are represented by category, so detailed behavior metrics can differ. Dates, sources, usage and spend remain visible. This is pseudonymous data.

Select the period, project and card theme. **Year to date** animates monthly totals unless reduced motion is enabled. **Save PNG** captures the complete card. **Save badge** creates a static SVG for GitHub. Add the file next to your README and reference it with `![Agent usage](agenting-desk.svg)`. Regenerate it to update totals.

**Present privately** hides the rest of the dashboard and shows an aggregate card. Live counts cover all projects. End the presentation before switching views. The PNG and SVG omit names, prompts, paths and file data. The underlying HTML still contains private information. Keep that file and ordinary full-report exports private.

### Monitor local work

On live Canvas choose **Enable alerts** and grant browser permission. Alerts cover new transitions to waiting while this page is connected. They omit project and task names. **Recent activity** retains up to 50 updates in memory. Choose a session and open **Tools** to play or scrub through up to 100 calls at equal intervals. Tool replay does not reconstruct original timings, conversation text or file contents.

On macOS with Swift installed, run the following from this checkout after installing the CLI from the same version.

```sh
swift scripts/menu.swift "$(command -v agenting-desk)"
```

The menu shows active and waiting counts, names of active projects, and estimated spend, tokens and sessions for today. Open dashboard, Open agents and New agent launch the corresponding CLI views. New agent opens the launch form for review. The standalone commands are `agenting-desk --new-agent` and `agenting-desk --menu-json` for local status data including project names. It refreshes once a minute. Choose **Quit** to stop it. For other status bars, `agenting-desk --menu-status` prints a single line and exits.

In a checkout with a standard GitHub HTTPS or SSH origin, the recent commits panel links to individual commits. The links open only when clicked.
