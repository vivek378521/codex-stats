# Agent Canvas

**Product specification, implementation guide and verification plan**

Agent Canvas is included in [codex-stats v1.29.0](../CHANGELOG.md#1290---2026-12-16).

Agent Canvas is a fourth dashboard view for monitoring local coding sessions. A developer should be able to answer three questions at a glance.

1. What is running across my projects?
2. Which agent needs me, and what is it asking?
3. What did the parent delegate, and how is each child progressing?

Run `agenting-desk` to open Agents directly. Look for the green **Live** indicator. The static HTML has a **Snapshot** badge. Only Canvas receives live updates.

For a demo from a source checkout with the project virtual environment, run
`PYTHONPATH=src .venv/bin/python -m codex_stats`. Start a local task in another terminal, wait for its first recorded event and follow **Latest activity**. Try dragging the parent while a child works. Use synthetic sessions for public recordings. Project names, models, tool names and IDs may be visible even when the Conversation tab is closed.

[Experience](#experience) · [Architecture](#architecture) · [Source adapters](#source-adapters) · [Data contracts](#data-contracts) · [Live monitoring](#live-monitoring) · [Privacy](#privacy) · [Delivery](#delivery) · [Acceptance tests](#acceptance-tests)

## Experience

### The first minute

Canvas starts with **Today** unless the user saved another range. Zoom out for project groups, use the session picker to inspect a specific card, or select **All Time** for older sessions. The **Needs you** control surfaces recorded requests. Respond in the original harness, including [embedded terminal windows](usage.md#interactive-agent-windows) launched with **＋ New agent**.

The sketch below is the original design target with fictional tasks. Current cards use a harness-recorded title, or a short title derived from the first user prompt when the harness records no subject, plus the last tool, recorded duration, model and token count. They exclude full conversations and question bodies. The [source table](#source-adapters) identifies where the inspector can retrieve visible messages.

```text
 Agenting Desk   Summary    Graphs    Stats    [Canvas]        Theme   Full screen
 ────────────────────────────────────────────────────────────────────────────────
 All harnesses ▾    All projects ▾    Status ▾    Today ▾    Find    [1 needs you]

  ▾ codex-stats                                      2 working · 1 waiting · 1 done
                                                ┌──────────────────────────────┐
                                      ╭─────────┤ Layout             ● Working │
                                      │         │ Place child agents           │
      ┌─────────────────────────┐     │         │ Editing layout.ts            │
      │ Codex         ● Working │     │         └──────────────────────────────┘
      │ Build the agent canvas  │     │         ┌──────────────────────────────┐
      │ Connecting events       ├─────┼─────────┤ Grouping          Ⅱ Waiting │
      │ GPT-5     18m · 84.2k   │     │         │ Group by project             │
      └─────────────────────────┘     │         │ How should worktrees appear? │
                                      │         └──────────────────────────────┘
                                      │         ┌──────────────────────────────┐
                                      ╰─────────┤ Tests                 ✓ Done │
                                                │ Test session discovery       │
                                                │ 24 tests passed              │
                                                └──────────────────────────────┘

  [−  100%  +] [Fit] [Auto layout]                                     [Minimap]
```

### Launch modes

| Entry point | Landing view | Behavior |
| --- | --- | --- |
| `agenting-desk` or normal desktop launch | Agents | Saves the report, starts the local worker and connects to its event stream in the background. |
| `agenting-desk --snapshot` or opening the saved HTML | Summary | The embedded graph, tools and usage work offline. No Canvas worker or conversation requests. |

The usual report path is `~/.cache/codex-stats/dashboard.html`. Summary, Graphs and Stats reflect the report timestamp in every mode. Use Refresh to update them. If the worker cannot start, the CLI reports the problem and opens the saved HTML. Existing leaderboard submission is separate and retains its own opt-out.

### Visual direction

Each project has a large folder heading and a matching tint on its cards, connectors and minimap entries. Cards repeat the project name so it stays visible after dragging or panning. Independent runs share a row when space permits. Related agents stay in branches with room between project groups.

Stable pixel avatars distinguish agents. **Plain icons** offers a simpler alternative. A short highlight identifies incoming changes and respects reduced motion. Text labels and symbols accompany the status colors. Below 50% zoom, cards hide the action line to reduce clutter.

### Navigation and persistence

- Pan the background, zoom around the pointer, drag cards, navigate the minimap or enter full screen. **Fit** changes the viewport. **Auto layout** can be undone.
- Combine harness, project, status, local time range and search. Search covers card labels, model, project and latest tool. The picker supports keyboard selection. **Reveal** exposes waiting sessions hidden by filters.
- Select a card for Usage, Tools and, when supported, Conversation. Follow a parent or child through the inspector. Press Escape to close it. Recent tools show names, outcomes and an error count. Raw commands and error bodies are excluded.
- Group by the hashed workspace identity derived from `SessionRecord.project_key`. Use the report's project labels. Place children to the right of parents. Preserve manually moved positions and the current drag when updates arrive. A new branch can change the automatic placement of unpinned neighbors.
- [store.ts](../frontend/canvas/src/store.ts) saves versioned card positions, pin and collapse state, viewport, filters, minimap and icon preference after a 300 ms debounce. Search queries and conversations are excluded. Live launches restore `canvas-layout.json` next to the report across port changes. Offline mode uses browser storage when available. Invalid preferences fall back to defaults.

## Architecture

```mermaid
flowchart TD
    S[Five local harnesses] --> D[Shared discovery and parsing helpers]
    D --> R[Existing report ingestion and metrics]
    R --> H[Self-contained dashboard HTML]
    R --> P[Allowlisted Canvas snapshot]
    P --> H
    D --> A[Canvas adapters]
    W[Directory watchers and SQLite checks] --> A
    A --> G[Session index and relationship graph]
    G --> L[Loopback HTTP server]
    A --> I[On-demand inspector reader]
    I --> L
    H --> C[Canvas frontend]
    L -->|Snapshot and SSE changes| C
    C -->|Inspector queries| L
    C -->|Layout preferences only| F[Local preference storage]
```

### Code map

| Component | Responsibility |
| --- | --- |
| [CLI](../src/codex_stats/cli.py), [display](../src/codex_stats/display.py), [desktop launcher](../packaging/launcher.py) | Project the report's ingested sessions before window aggregation, embed the local bundle, start the worker and open the browser. The frozen app has a private worker entry point. |
| [Models](../src/codex_stats/canvas/models.py), [snapshot](../src/codex_stats/canvas/snapshot.py), [status](../src/codex_stats/canvas/status.py) | Build allowlisted summaries from `SessionDetails`, resolve parent links and evaluate evidence. Reuse project, token and pricing helpers. |
| [Monitor](../src/codex_stats/canvas/monitor.py), [rollout](../src/codex_stats/canvas/rollout.py) | Reuse [discovery](../src/codex_stats/ingest.py), [source parsing](../src/codex_stats/sources.py) and [DeepSeek parsing](../src/codex_stats/dsh_ingest.py). Each source has its own worker and last successful map. |
| [Server](../src/codex_stats/canvas/server.py), [inspector](../src/codex_stats/canvas/inspector.py) | Serve the browser, authenticate requests, publish changes, page dialogue and validate layout writes. |
| [React entry](../frontend/canvas/src/main.tsx), [live client](../frontend/canvas/src/live.ts), [Canvas](../frontend/canvas/src/Canvas.tsx) | Maintain a session map even on Summary. Mount the interactive surface when active. Separate layout, selection and filtering from incoming data. |
| [Layout](../frontend/canvas/src/layout.ts), [cards](../frontend/canvas/src/SessionNode.tsx), [toolbar](../frontend/canvas/src/Toolbar.tsx), [inspector](../frontend/canvas/src/Inspector.tsx) | Render project groups, delegation trees, status indicators, navigation and detail tabs. |

The report normally reads the newest 2,000 sessions per source, configurable through `CODEX_STATS_MAX_SESSIONS`. The embedded graph uses those sessions before project drilldowns truncate them. Live workers bypass the report limit and index older history separately. Canvas-only child discovery does not add those children to the report's usage totals.

### Frontend and build

React Flow, React and TypeScript are bundled locally with Vite. The [build](../frontend/canvas/vite.config.ts) writes `canvas.js` and `canvas.css` into the Python package. The dashboard embeds both once. Users need no Node runtime, CDN or frontend development server. [Contributor instructions](../CONTRIBUTING.md#rebuild-agent-canvas-assets) cover the lockfile, build and Chromium tests. CI checks that a rebuild matches the committed assets.

## Source adapters

| Harness | Live discovery and updates | Parent evidence | Inspector and state |
| --- | --- | --- | --- |
| Codex | Read `state_5.sqlite` threads, then tail their rollout JSONL. New threads require a database row. | `session_meta.source.subagent.thread_spawn.parent_thread_id` inside the payload, or the payload’s top-level `parent_thread_id` for Guardian reviews (dashed purple lines) | Dialogue, usage, tools, turn events, unresolved `request_user_input` and matching results. |
| Claude Code | Scan project JSONL and nested `<parent>/subagents/*.jsonl`. Reparse changed files. | Parent directory and scoped child filename | Dialogue, usage, tools, `AskUserQuestion` and `end_turn`. |
| OpenCode | Check `opencode.db` and WAL for changes, then refresh the source. | Optional `session.parent_id` | Latest message role, completion and error metadata, plus the session archive timestamp when available. |
| Hermes | Check `state.db` and WAL for changes, then refresh the source. | No verified mapping | Latest message role, tool calls and finish reason when available. An explicit session end takes priority. |
| DeepSeek Harness | Reparse changed latest-generation logs, including zstd when a decoder is available. | No verified mapping | Dialogue, usage, tools and recorded turn-end reasons. |

See [source locations and overrides](usage.md#data-sources). Neither similar prompts nor timestamps prove parentage. Unknown formats, unavailable files and locks can delay or prevent updates. Only supported, readable records can appear.

## Data contracts

### Session summary

Use a stable harness-qualified key such as `codex:thread-42`. When child IDs are scoped to a parent, include that scope in the key. Store native identifiers and source paths in the server's index. Expose only the fields required by the current view. This abbreviated example uses fictional data. The [Python model](../src/codex_stats/canvas/models.py) and [TypeScript contract](../frontend/canvas/src/types.ts) list all fields.

```json
{
  "id": "codex:thread-42",
  "source": "codex",
  "project_key": "project-7",
  "project_name": "codex-stats",
  "title": "Review the canvas layout",
  "agent_name": "Codex",
  "is_subagent": true,
  "parent_id": "codex:thread-11",
  "model": "GPT-5",
  "status": {
    "state": "waiting",
    "reason": "input_requested",
    "at": "2026-12-15T10:30:00Z",
    "evidence": {"type": "turn_signal", "event": "input_requested"}
  },
  "created_at": "2026-12-15T10:26:00Z",
  "updated_at": "2026-12-15T10:30:00Z",
  "ended_at": null,
  "input_tokens": 7200,
  "output_tokens": 1200,
  "total_tokens": 8400,
  "cost_usd": null,
  "cost_basis": "unknown",
  "revision": 17
}
```

Use UTC timestamps on the wire and local dates for display. Duration runs from the recorded start to the latest recorded activity. Costs are recorded, estimated or unknown. A parent and child retain independent usage. The snapshot rejects ambiguous links, self-links and cycles, and retains explicit parent IDs when the parent is missing.

### Status inference

The [Board follow-up window](usage.md#task-workspace) controls card placement separately from execution status. Status refers to the latest evidenced turn. The internal `done` state appears as **Turn ended**. Connection status is shown independently in the inspector. **Working** needs a signal less than two minutes old and **Needs you** expires after 24 hours. The live index reevaluates expiry during idle polls. The saved snapshot never asserts Working, Repeating or Needs you.

| State | Sufficient evidence | Guard against |
| --- | --- | --- |
| Repeating | At least ten consecutive matching calls in a turn that still qualifies as Working | The same tool with different or missing arguments, a pending request, or evidence of failure based only on the count |
| Working | Active turn start or ongoing execution with current evidence | File modification time alone, a stale start event or an old unmatched tool call |
| Waiting for input | Explicit unresolved approval, clarification or input request | Generic assistant text ending with a question mark |
| Completed | Explicit successful completion of the latest run or turn | Silence, a closed file or one successful tool result |
| Failed | Explicit terminal failure for the current run or turn | Retried tool errors, user cancellation or an ambiguous end marker |
| Unknown | Missing, ambiguous, contradictory or stale evidence | Inventing a result from inactivity |

Codex, Claude Code and DeepSeek Harness compare the tool name and complete arguments using a transient digest. JSON object key order is ignored. Results do not interrupt a streak. An explicit input request or terminal outcome takes priority. The browser receives the streak length without arguments or digests.

Large reports embed the Canvas JSON as gzip above 512,000 serialized characters. Offline reports defer decompression until Canvas opens. A browser with DecompressionStream support is required for these reports. Live reports start decoding on load so monitoring can start in the background. Search and status filters run before the graph is paged into groups of 500 sessions.

New turns supersede earlier outcomes. Codex tracks turn IDs, pending calls and matching answers. Late accounting can update usage after completion. Interrupted and expired turns return to **Unknown**.

## Live monitoring

### Process lifecycle

1. On macOS and Linux, check for an existing worker through a Unix socket in a user-only directory scoped to the dashboard path. Reopening requests a fresh one-use URL from that worker and retains its report and running terminals. For a new workspace, write the self-contained report. Start a detached Python worker, or the packaged executable with `--canvas-worker`. The parent waits up to eight seconds for a private temporary readiness file.
2. Bind only to `127.0.0.1` on an OS-selected port. Open a one-use URL in a desktop window or the browser with `--browser`. Unused keys expire after 60 seconds. The worker holds the generated HTML in memory and injects the live mount and preferences only for authenticated requests.
3. The browser connects with EventSource. It keeps the subscription while switching tabs within the dashboard. Green **Live** means the browser is connected. Indexing or degraded messages describe source readiness separately.
4. When the stream drops, keep the last graph and show **Reconnecting**, then **Offline** after seven seconds. EventSource retries. A new connection receives a fresh per-source view. If the worker exited, rerun the CLI.
5. The worker shuts down after about 60 seconds without an active stream, authenticated reads or running Canvas terminals.

### Change detection

Each source waits 400 ms between scans. File readers compare inode, byte length and modification time. Codex also compares thread metadata and retains the offset of the last complete line. It retries torn lines, skips malformed JSON and starts over on a detected replacement or truncation. New file reads receive roughly 220 ms per scan before deferring more history. One large file can take longer. Claude Code and DeepSeek reparse changed files. SQLite sources use read-only connections and detect WAL changes even if the main file has not changed.

Workers publish per-source maps under a condition variable. Readers compare against their previous maps and skip untouched sources. Slow clients can miss intermediate states but receive the latest values. Each update avoids rebuilding the rest of the report. Locked or unreadable sources retry independently. Existing cards stay visible during the initial backfill.

### HTTP and Server-Sent Events

The first two routes are at the server root. All remaining paths are relative to a random `/dashboard-<id>/` prefix and require the scoped cookie.

| Route | Contract |
| --- | --- |
| `GET /` | Return the bootstrap script with no private report content. Remove the URL fragment from browser history. |
| `POST /session` | Redeem the one-use launch secret and receive an HttpOnly, SameSite=Strict cookie and the private path. |
| `GET ./` | Dashboard with embedded summaries, live flag and validated preferences. |
| `POST codex-control` | Requires a local dashboard cookie, same origin, `X-Canvas: codex-control` and an indexed thread. Checks the local daemon over its Unix socket. Only an explicit send issues `turn/steer`, guarded by the active turn ID. |
| `POST terminal` | Requires the dashboard cookie, same origin and `X-Canvas: terminal`. List installed harnesses, browse folders, launch, poll recent bytes by offset, send input, resize or end a managed terminal. |
| `GET events` | SSE with an integer revision ID, JSON data and keepalive comments every three seconds during idle periods. Up to eight streams per worker. |
| `GET messages?id=…&before=…` | Resolve a known indexed session and return up to 30 visible messages of up to 4,000 characters each. Omit `before` for the latest page. |
| `PUT layout` | Same-origin request with `X-Canvas: layout`. Validate version, fields, coordinates and the 512 KiB size limit. Replace the preferences file atomically. |

Example SSE event for a removed session, with the source health map abbreviated.

```text
id: 481
data: {"upsert":[],"removed":["codex:thread-42"],"reset":[],"health":{"codex":"ready"}}

```

`upsert` contains complete new or changed summaries. `removed` lists missing IDs. `reset` identifies sources whose current state accompanies the first update on a connection. The browser reconciles by ID, preserves insertion order and clears unconfirmed cards once a source is ready. Reconnection uses the current graph without an event replay buffer. Message bodies travel only through the selected conversation request. Older pages stay put as new activity arrives.

### Latency and scale

The goal is **under two seconds** from a complete readable local write to a visible change in a connected foreground browser. The [live browser test](../frontend/canvas/test/live.mjs) times through the DOM assertion and two animation frames. One local Chromium run with synthetic data produced the following results.

| Event | Milliseconds |
| --- | ---: |
| Finish a partial Codex token update | 338 |
| New assistant reply | 479 |
| Input request | 412 |
| Matching answer | 334 |
| Turn completion | 850 |
| New Codex child | 367 |
| New Claude Code session | 828 |

These measurements cover a small fixture on one machine. Disk latency, database refreshes, long logs, historical indexing and suspended browsers can exceed the target. A harness that buffers events adds time before the first readable write. Stress tests should measure 10,000 sessions during backfill, burst latency, idle CPU, memory and navigation frame times.

## Privacy

The feature runs entirely on the user's machine. It requires no account, cloud service, LLM call, external telemetry, harness hook or configuration file.

- **Read-only sources.** SQLite is opened in read-only mode. The monitor only reads harness logs. Separately, [the terminal manager](../src/codex_stats/canvas/terminals.py) runs user-selected CLIs with local account permissions. Only launch in trusted directories. Input and output stay out of saved reports. Harnesses may record their own history. The user's layout is stored separately.
- **Local access.** Validate Host, Origin and fetch-site headers. Private responses use no-store. The server suppresses request logs and restricts writes to validated layout updates. The browser never supplies a filesystem path.
- **Conversation boundaries.** Only indexed logs under their source root are eligible. Render text as text. Exclude reasoning, system events and raw tool payloads. User and assistant messages can themselves contain secrets.
- **Saved report.** The embedded Canvas uses an explicit summary allowlist. The one-use secret, conversations and raw arguments stay out of it. Project labels and other report data can still be sensitive. The optional leaderboard flow is independent. Use the synthetic demo for sharing.

## Delivery

The three implementation phases share a single data model. Phase 1 supplies the offline graph, project grouping and summary inspection. Phase 2 adds the private server, source readers, event stream, state inference and conversation pages. Phase 3 resolves explicit parent references and draws child branches. The matrix above lists current support. The release checklist below also includes scenarios requiring further validation.

## Acceptance tests

| Scenario | Expected result |
| --- | --- |
| More than five sessions in one project and more than 2,000 in one source | All supported session IDs are reachable in live All Time without changing configuration. Snapshot coverage and existing report totals stay accurate. |
| New project, session, child, tool result or message | A foreground live browser shows each readable update within two seconds, including while history indexes. |
| A real input request, reply, terminal failure and resumed turn | The correct state and evidence appear. The attention queue clears resolved requests. |
| Long-running silent task, cancelled question, retried tool failure or missing metadata | No invented success, terminal failure or input request. Unsupported fields remain unknown. |
| Explicit parent, late parent, nested child, orphan, duplicate or conflicting relationship | Verified edges appear once. Unsupported edges remain absent. The graph has no cycles. |
| Same workspace basename in two directories, identical IDs in two harnesses | Distinct groups and identities survive refresh and live updates. |
| Drag during an incoming event, change filters, reload on a different port | No position jump, lost selection or layout reset. Fit preserves manual positions. |
| Inspect a waiting agent and its parent | The inspector explains the status. The user can inspect supported conversations and answer in the original harness. |
| Partial line, damaged record, truncated log, compressed generation change, unavailable decoder or locked database | Healthy sources remain interactive. Affected sources disclose gaps and recover where possible. |
| Disconnect and reconnect, or let the worker exit | Reconnect resynchronizes by ID. After shutdown the dashboard explains how to relaunch. |
| Hostile transcript text, unknown ID, unauthorized origin or missing credential | No script execution, arbitrary file reads or unauthorized private responses. |
| Inspect a unique synthetic secret, then save, export, print or prepare leaderboard submission | The marker is absent from static HTML, preferences, diagnostics, aggregate payloads and shareable files. |
| Offline file, desktop bundle, disabled leaderboard, unavailable browser or failed live server | The existing report remains usable and the user receives an accurate fallback message. |
| Keyboard navigation, reduced motion, both themes, small screens and large history | Core tasks remain reachable without relying on color, animation or precision dragging. |

Run Python unit and integration tests with temporary SQLite databases, JSONL files and compressed fixtures. Include WAL-only commits and source replacement. Use a real browser for interaction, accessibility, reconnection, network isolation and latency tests. Run the existing [CI checks](../.github/workflows/ci.yml) on Python 3.11–3.14 and retain the repository's 85% coverage gate.

```sh
ruff check src tests
mypy src/codex_stats
PYTHONPATH=src python -m coverage run -m unittest discover -s tests -v
python -m coverage report
python -m build
python packaging/build_app.py
```

The frontend checks run from `frontend/canvas` after installing Node 22+.

```sh
npm ci
npm run typecheck
npm run build
npx playwright install chromium --only-shell
npm test
```

[Snapshot tests](../tests/test_canvas.py) cover projection, parentage and privacy. [Live tests](../tests/test_canvas_live.py) cover read-only discovery, WAL updates, rotation, evidence expiry, message pages, stream reconciliation, authentication, preferences and shutdown. [Offline Chromium checks](../frontend/canvas/test/canvas.mjs) cover interaction and persistence. [Live Chromium checks](../frontend/canvas/test/live.mjs) drive the real CLI with a temporary home, enforce same-origin requests and verify both launch modes.

## Remaining validation and design work

- Exercise signed or packaged desktop builds on macOS, Windows and Linux. Verify recovery under sustained lock contention, very large archives and browser suspension.
- Measure foreground latency for all harnesses and investigate incremental database queries for large histories.
- Validate additional relationship mappings and explicit state signals with representative source fixtures. Consider opt-in task labels, pending question previews and richer error details only after reviewing exposure during screen sharing.

## Future scope

Execution replay, desktop notifications, session resumption, file-level activity views, dependency graphs beyond delegation and cross-machine monitoring are deferred. Running or controlling agents would require a separate design and permission model.
