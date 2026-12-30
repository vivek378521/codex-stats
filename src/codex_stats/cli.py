from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import webbrowser
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

from .canvas import build_canvas_snapshot
from .commits import collect_recent_commits, github_repository
from .config import (
    BudgetConfig,
    ConfigError,
    Paths,
    PricingConfig,
    load_budget_config,
    load_pricing_or_default,
)
from .desktop import launch_window
from .display import format_dashboard_html
from .ingest import ENV_MAX_SESSIONS
from .insights import comparison_data
from .leaderboard import (
    DEFAULT_IDLE_TIMEOUT_SECONDS,
    ENV_IDLE_TIMEOUT,
    LeaderboardConfig,
    LeaderboardSubmitServer,
    total_page_html,
)
from .metrics import (
    DEFAULT_IDLE_BRANCH_DAYS,
    compare_projects,
    estimate_detail_cost,
    filter_details_by_project,
    local_date,
    summarize_activity_heatmap_from_details,
    summarize_badges,
    summarize_behavior_from_details,
    summarize_branches_from_details,
    summarize_compare_from_details,
    summarize_context_hygiene_from_details,
    summarize_costs_from_details,
    summarize_daily_from_details,
    summarize_details,
    summarize_efficiency_from_details,
    summarize_efficiency_trend,
    summarize_expensive_session,
    summarize_files_from_details,
    summarize_history_from_details,
    summarize_insights_from_details,
    summarize_leaks,
    summarize_outcomes_from_details,
    summarize_project_cost_change,
    summarize_project_drilldowns_from_details,
    summarize_projects_from_details,
    summarize_providers_from_details,
    summarize_regression,
    summarize_runway,
    summarize_source_breakdown_from_details,
    summarize_source_daily_from_details,
    summarize_takeaways,
    summarize_tool_efficiency_from_details,
    summarize_top_sessions_from_details,
    summarize_waste_from_details,
    summarize_work_rhythm,
    summarize_wrapped_records,
    yearly_activity,
)
from .models import (
    CostSummary,
    DashboardData,
    DashboardScope,
    DashboardWindow,
    SessionDetails,
    SourceHealth,
)
from .policy import (
    apply_policy,
    collect_policy_findings,
    format_policy_report,
    policy_output_path,
    render_policy_block,
)
from .protocol import install_protocol_handler, protocol_action
from .sources import Source, iter_sources
from .state import IngestCache, Snapshot, StateStore, ingest_fingerprint
from .t3 import merge_t3
from .telemetry import build_telemetry_report, write_telemetry_report
from .totals import compute_total_stats


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codex-stats" if Path(sys.argv[0]).stem == "codex-stats" else "agenting-desk",
        description="Open the local coding-agent workspace in a desktop window.",
    )
    parser.add_argument("--browser", action="store_true", default=argparse.SUPPRESS,
                        help="Use your web browser instead of the desktop window.")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--private", action="store_true", help="Open a separate pseudonymous offline dashboard.")
    actions.add_argument("--menu-json", action="store_true", default=argparse.SUPPRESS,
                         help="Print local menu bar metrics and active project names.")
    actions.add_argument("--new-agent", action="store_true", default=argparse.SUPPRESS,
                         help="Open the live agent launcher.")
    actions.add_argument("--menu-status", action="store_true", help="Print aggregate menu bar status and exit.")
    actions.add_argument("--snapshot", action="store_true", help="Open the saved HTML only, without live monitoring.")
    actions.add_argument("--live", action="store_true", help=argparse.SUPPRESS)
    actions.add_argument(
        "--install-helper",
        action="store_true",
        help="Register the codexstats:// protocol handler used by the leaderboard website.",
    )
    actions.add_argument(
        "--protocol-url",
        metavar="URL",
        help="Handle a codexstats:// URL. Used by the registered helper.",
    )
    actions.add_argument(
        "--calculate-total",
        action="store_true",
        help="Calculate the all-time token total and open the publish dialog.",
    )
    actions.add_argument(
        "--telemetry-report",
        action="store_true",
        help="Write a local JSON and Markdown report of what each coding agent harness sends off this machine.",
    )
    actions.add_argument(
        "--policy",
        action="store_true",
        help="Generate repo-specific agent instructions from repeated waste in this repository.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write the generated policy to a new AGENTS.codex-stats.md/CLAUDE.codex-stats.md file. Requires --policy.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Update the managed codex-stats block inside existing AGENTS.md/CLAUDE.md. Requires --policy.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if (args.write or args.overwrite) and not args.policy:
        parser.error("--write and --overwrite require --policy")
    if args.install_helper:
        location = install_protocol_handler()
        print(f"Registered codexstats://calculate and codexstats://dashboard at {location}")
        return 0
    if args.protocol_url is not None:
        return _handle_protocol_url(args.protocol_url)
    if args.calculate_total:
        return _run_total_flow()
    paths = Paths.discover()
    if args.private:
        report = _private_dashboard(paths)
        output = _write_dashboard_output(format_dashboard_html(report), paths.dashboard_file.with_name("private.html"))
        print(f"Wrote presentation dashboard to {output}")
        if getattr(args, "browser", False):
            _open_report_in_browser(output)
            return 0
        return _open_desktop(output)
    if getattr(args, "menu_json", False):
        print(json.dumps(_menu_summary(paths)))
        return 0
    if args.menu_status:
        print(_menu_status(paths))
        return 0
    if args.telemetry_report:
        return _run_telemetry_report(paths)
    if args.policy:
        return _run_policy(paths, write=args.write, overwrite=args.overwrite)

    if not args.snapshot:
        from .canvas.service import reconnect

        try:
            existing = reconnect(paths)
        except OSError as exc:
            print(f"Could not reconnect to the workspace: {exc}")
            return 1
        if existing:
            if getattr(args, "new_agent", False):
                existing = existing.replace("/#", "/?launch#", 1)
            if not getattr(args, "browser", False):
                return _open_desktop(existing)
            if not webbrowser.open(existing):
                print(f"Open this private local URL: {existing}")
            return 0

        if not getattr(args, "browser", False):
            from .canvas.server import launch

            try:
                url = launch(paths, canvas_first=True, background_report=True)
            except OSError:
                url = None
            if url:
                if getattr(args, "new_agent", False):
                    url = url.replace("/#", "/?launch#", 1)
                return _open_desktop(url)

    dashboard = _build_dashboard(paths)
    submit_server = _start_leaderboard(dashboard)
    output_path = _write_dashboard_output(
        format_dashboard_html(dashboard, leaderboard=_leaderboard_preview(submit_server)),
        paths.dashboard_file,
    )
    print(f"Wrote dashboard to {output_path}")
    live_url = None
    if not args.snapshot:
        from .canvas.server import launch

        try:
            new_agent = getattr(args, "new_agent", False)
            live_url = launch(paths, canvas_first=True)
            if new_agent and live_url:
                live_url = live_url.replace("/#", "/?launch#", 1)
        except OSError:
            pass
        if not live_url:
            print("Live Canvas unavailable. Opening the saved snapshot.")
    if not getattr(args, "browser", False):
        status = _open_desktop(live_url or output_path)
        if status:
            if submit_server:
                submit_server.close()
            return status
    elif live_url:
        if webbrowser.open(live_url):
            print("Opened dashboard in browser. Live Canvas stops automatically after the tab closes.")
        else:
            print(f"Open this private local URL: {live_url}")
    elif _open_report_in_browser(output_path):
        print(f"Opened dashboard in browser: {output_path}")
    else:
        print(f"No browser could be opened automatically. Open this file: {output_path}")
    return _run_submit_endpoint(submit_server)


def _handle_protocol_url(url: str) -> int:
    try:
        action = protocol_action(url)
    except ValueError as error:
        print(f"Ignoring invalid helper URL: {error}")
        return 2
    if action == "calculate":
        return _run_total_flow()
    return _run_dashboard_flow()


def _run_total_flow() -> int:
    stats = compute_total_stats()
    print(f"All-time tokens: {stats.total_tokens:,}")
    config = LeaderboardConfig.for_helper()
    if config is None or stats.total_tokens <= 0 or not stats.clis:
        print("Nothing to publish, or leaderboard submissions are disabled on this machine.")
        return 0
    server = LeaderboardSubmitServer(config, stats_provider=lambda: stats)
    server.bind()
    server.set_page_html(total_page_html(stats, server.submit_path))
    print(f"Open the publish dialog at {server.page_url}")
    if not webbrowser.open_new(server.page_url):
        print(f"No browser could be opened automatically. Open this URL: {server.page_url}")
    try:
        server.serve_until_idle(_idle_timeout_seconds())
    except KeyboardInterrupt:
        print("\nPublish dialog closed.")
    finally:
        server.close()
    return 0


def _run_telemetry_report(paths: Paths) -> int:
    report = build_telemetry_report(paths)
    json_path, markdown_path = write_telemetry_report(report, paths.output_dir)
    print(report.to_terminal())
    print(f"Wrote JSON report to {json_path}")
    print(f"Wrote Markdown report to {markdown_path}")
    return 0


def _run_policy(paths: Paths, *, write: bool = False, overwrite: bool = False) -> int:
    project_path = _current_repo_path()
    pricing, config_error = load_pricing_or_default(paths)
    selected_sources, source_details, _ = _ingest_sources(paths)
    details = [
        detail
        for source in selected_sources
        for detail in source_details[source.key]
        if _path_matches_project(detail, project_path)
    ]
    report = collect_policy_findings(details, project_path=project_path, pricing=pricing)
    try:
        patches = apply_policy(report, write=write or overwrite, overwrite=overwrite)
    except (OSError, ValueError) as error:
        print(f"Could not update policy files: {error}")
        return 2
    if config_error is not None:
        print(f"Warning: {config_error}")
    print(format_policy_report(report, patches, write=write or overwrite, overwrite=overwrite), end="")
    return 0


def _run_dashboard_flow() -> int:
    paths = Paths.discover()
    dashboard = _build_dashboard(paths)
    output_path = _write_dashboard_output(format_dashboard_html(dashboard), paths.dashboard_file)
    print(f"Wrote dashboard to {output_path}")
    if _open_report_in_browser(output_path):
        print(f"Opened dashboard in browser: {output_path}")
    else:
        print(f"No browser could be opened automatically. Open this file: {output_path}")
    return 0


def _run_submit_endpoint(server: LeaderboardSubmitServer | None) -> int:
    """Keep the dashboard submittable, then hand the shell back.

    The Submit button posts to a loopback endpoint, and the only copy of the page
    that can post lives in the browser, so the endpoint cannot be closed the moment
    the dashboard opens. It is detached into its own process so this command still
    returns immediately, and that process stops on its own once nobody submits.
    """
    if server is None:
        return 0
    timeout = _idle_timeout_seconds()
    try:
        detached = server.detach(timeout)
    except OSError:
        detached = False
        server.start()
    if not detached:
        # No fork on this platform, so this process owns the endpoint and has to
        # stay alive to serve it. Say so rather than appearing to hang.
        minutes = max(round(timeout / 60.0), 1)
        print(
            f"Leaderboard enabled: Submit to Leaderboard stays available for {minutes} "
            f"minute{'s' if minutes != 1 else ''}. Press Ctrl+C to stop it now."
        )
        try:
            server.serve_until_idle(timeout)
        except KeyboardInterrupt:
            print("\nLeaderboard submit endpoint stopped.")
        finally:
            server.close()
        return 0
    print(
        f"Leaderboard enabled: Submit to Leaderboard stays available for "
        f"{_duration_label(timeout)}. This command has returned; the endpoint stops on its own."
    )
    return 0


def _duration_label(seconds: float) -> str:
    if seconds < 60:
        return f"{int(seconds)} second{'s' if seconds != 1 else ''}"
    minutes = seconds / 60.0
    rounded = round(minutes)
    if rounded == 1:
        return "1 minute"
    return f"{rounded} minutes" if abs(minutes - rounded) < 0.5 else f"{minutes:.1f} minutes"


def _start_leaderboard(dashboard: DashboardData) -> LeaderboardSubmitServer | None:
    """Bind the loopback submit endpoint when the leaderboard is configured.

    Binding, rather than serving, happens here: the generated HTML has to carry a
    URL that is already live, and the port is only known once the socket exists.
    Nothing accepts connections until ``detach`` hands the socket off.
    """
    config = LeaderboardConfig.from_env()
    if config is None:
        return None
    server = LeaderboardSubmitServer(config, dashboard)
    server.bind()
    return server


def _leaderboard_preview(server: LeaderboardSubmitServer | None) -> dict[str, object] | None:
    if server is None:
        return None
    return server.preview()


def _idle_timeout_seconds() -> float:
    """How long the detached submit endpoint waits for a submission before exiting.

    The dashboard is a file the browser already holds, so the endpoint that page
    talks to has to outlive the run that wrote it. Bounding that wait is what stops
    every invocation from leaving a process behind: without a deadline the command
    never returns, and a tool you run from a shell has to give the shell back.
    """
    raw = os.environ.get(ENV_IDLE_TIMEOUT, "").strip()
    if not raw:
        return DEFAULT_IDLE_TIMEOUT_SECONDS
    try:
        seconds = float(raw)
    except ValueError:
        return DEFAULT_IDLE_TIMEOUT_SECONDS
    return max(seconds, 0.0)


def _current_repo_path() -> Path:
    cwd = Path.cwd()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return cwd
    if result.returncode == 0 and result.stdout.strip():
        return Path(result.stdout.strip())
    return cwd


def _path_matches_project(detail: SessionDetails, project_path: Path) -> bool:
    cwd = (detail.session.cwd or "").strip()
    if not cwd:
        return False
    try:
        session_path = Path(cwd).expanduser().resolve()
        target = project_path.expanduser().resolve()
    except OSError:
        session_path = Path(cwd).expanduser()
        target = project_path.expanduser()
    return session_path == target or target in session_path.parents or session_path in target.parents


def _ingest_sources(paths: Paths) -> tuple[list[Source], dict[str, list[SessionDetails]], list[SourceHealth]]:
    selected_sources = iter_sources(paths)
    source_details: dict[str, list[SessionDetails]] = {}
    source_health: list[SourceHealth] = []
    cache = IngestCache(paths.dashboard_file.parent)
    max_sessions = os.environ.get(ENV_MAX_SESSIONS, "")
    for source in selected_sources:
        error: str | None = None
        fingerprint = None if source.incremental_codex else ingest_fingerprint(source.path_hint, max_sessions)
        details = cache.get(source.key, fingerprint)
        if details is None:
            try:
                details = cache.codex_sessions(paths) if source.incremental_codex else source.ingest()
            except Exception as exc:  # one broken transcript must not hide every other tool
                details = []
                error = f"{type(exc).__name__}: {exc}"
            if error is None:
                cache.put(source.key, fingerprint, details)
        source_details[source.key] = details
        source_health.append(
            SourceHealth(
                key=source.key,
                label=source.label,
                available=source.available,
                path=source.path_hint,
                sessions=len(details),
                note=source.note,
                error=error,
            )
        )
    cache.save()
    merge_t3(selected_sources, source_details, source_health)
    return selected_sources, source_details, source_health


def _private_dashboard(paths: Paths) -> DashboardData:
    from .privacy import presentation_rows

    now = datetime.now().astimezone()
    pricing, error = load_pricing_or_default(paths)
    _, sources, health = _ingest_sources(paths)
    rows, rates = presentation_rows([row for items in sources.values() for row in items], pricing)
    scope = _build_scope(key="overview", label="Overview", description="Presentation copy", source="all",
                         details=rows, pricing=rates, now=now, build_tool_breakdown=True)
    note = "Presentation copy · Names and paths replaced. Dates, counts and estimated costs remain visible."
    if error or any(item.error for item in health):
        note += " Some sources or configured rates could not be read."
    return DashboardData(generated_at=now, scopes=[scope], coverage_note=note,
                         comparisons=comparison_data(rows, now, rates, BudgetConfig()),
                         canvas=build_canvas_snapshot(rows, generated_at=now, pricing=rates).to_dict())


def _menu_summary(paths: Paths) -> dict[str, object]:
    from collections import Counter

    from .canvas.status import infer_canvas_status

    now = datetime.now().astimezone()
    _, sources, health = _ingest_sources(paths)
    details = [item for source in sources.values() for item in source]
    pricing, error = load_pricing_or_default(paths)
    events = [infer_canvas_status(item, activity_at=None, live_at=now).state for item in details]
    states = Counter(events)
    projects = Counter(
        item.session.project_name[:60] for item, state in zip(details, events, strict=True)
        if state in ("working", "repeating", "waiting")
    )
    today = _details_for_last_days(details, 1, now)
    rows = comparison_data(today, now, pricing, BudgetConfig())["rows"]
    cost = sum(row["cost"] for row in rows) / 1e6
    partial = error or any(h.error for h in health) or any(row.get("missing") for row in rows)
    price = "Partial data" if partial else f"${cost:.2f}"
    return {
        "price": price,
        "active": states["working"] + states["repeating"],
        "waiting": states["waiting"],
        "tokens": sum(item.effective_total_tokens() for item in today),
        "sessions": len(today),
        "projects": [f"{name} · {count}" for name, count in projects.most_common(8)],
    }


def _menu_status(paths: Paths) -> str:
    data = _menu_summary(paths)
    return f"{data['price']} · {data['active']} active · {data['waiting']} waiting"


def _workspace_shell() -> str:
    """Render the live controls without opening any history, caches or repositories."""
    from .overview import icon

    now = datetime.now().astimezone()
    scope = _build_scope(key="overview", label="Overview", description="", source="all",
                         details=[], pricing=PricingConfig(), now=now)
    page = format_dashboard_html(DashboardData(generated_at=now, scopes=[scope]))
    cards = "".join(
        f'<div class="readout"><div><i>{icon(label)}</i>{label}</div><b></b><span></span></div>'
        for label in ("Tokens", "Estimated cost", "Sessions", "Requests")
    )
    loading = f"""
    <section class="report-loading" hidden>
      <div class="loading-head">
        <div class="loading-mark" aria-hidden="true"><i></i><i></i><i></i></div>
        <div><h1>Preparing insights</h1>
          <p role="status">Reading local session history…</p></div>
      </div>
      <div class="loading-preview" aria-hidden="true">
        <div class="readouts">{cards}</div>
        <div class="analysis">
          <section><h3>Daily usage</h3><div class="loading-plot"></div></section>
          <section><h3>Tokens by project</h3><div class="loading-projects">
            <i></i><i></i><i></i><i></i></div></section>
        </div>
      </div>
    </section>"""
    return page.replace("</header>", "</header>" + loading, 1)


def _build_dashboard(paths: Paths, now: datetime | None = None) -> DashboardData:
    current_time = now or datetime.now().astimezone()
    pricing, config_error = load_pricing_or_default(paths)
    budget, budget_error = _load_budget_or_default(paths)
    if config_error is None and budget_error is not None:
        config_error = budget_error
    selected_sources, source_details, source_health = _ingest_sources(paths)
    all_details = [detail for source in selected_sources for detail in source_details[source.key]]

    overview = _build_scope(
        key="overview",
        label="Overview",
        description="Every tool combined. Start here to see total activity, spend, and where the work happened.",
        source="all",
        details=all_details,
        pricing=pricing,
        budget=budget,
        now=current_time,
        build_tool_breakdown=True,
    )
    tool_scopes = [
        _build_scope(
            key=source.key,
            label=source.label,
            description=source.description,
            source=source.key,
            details=source_details[source.key],
            pricing=pricing,
            now=current_time,
        )
        for source in selected_sources
    ]
    # compute regression and leaks summary for top level
    # build a merged leaks summary from overview windows? take first window (overview has multiple windows)
    leaks_summary = None
    try:
        ov_win = next((window for window in overview.windows if window.key == "month"), None)
        if ov_win and ov_win.leaks:
            leaks_summary = ov_win.leaks
    except Exception:
        pass
    # Regression compares the rolling 30-day window. Today is partial by definition,
    # so snapshotting it made every morning look like a collapse in efficiency.
    regression_summary = None
    regression_stdout = None
    try:
        store = StateStore(paths.dashboard_file.parent)
        prev = store.load()
        if ov_win and ov_win.summary.sessions > 0:
            eff = ov_win.efficiency
            beh = ov_win.behavior
            br = ov_win.branches
            cur = {
                'cost_per_1k_lines': eff.cost_per_1k_lines if eff and eff.tracked else None,
                'repeat_rate': beh.repeat_rate if beh and beh.supported else None,
                'read_only_cost_share': eff.read_only_cost_share if eff and eff.tracked else None,
            }
            if prev is not None and prev.window_key == ov_win.key:
                prevd = {
                    'cost_per_1k_lines': prev.cost_per_1k_lines,
                    'repeat_rate': prev.repeat_rate,
                    'read_only_cost_share': prev.read_only_cost_share,
                }
                regression_summary, regression_stdout = summarize_regression(cur, prevd)
            snap = Snapshot(
                generated_at=current_time,
                window_key=ov_win.key,
                window_label=ov_win.label,
                cost_per_1k_lines=eff.cost_per_1k_lines if eff and eff.tracked else None,
                repeat_rate=beh.repeat_rate if beh and beh.supported else None,
                repeat_time_rate=beh.repeat_time_rate if beh and beh.supported else None,
                read_only_cost_share=eff.read_only_cost_share if eff and eff.tracked else None,
                read_write_ratio=beh.read_write_ratio if beh and beh.supported else None,
                unrated_sessions=ov_win.summary.unrated_sessions,
                total_tokens=ov_win.summary.total_tokens,
                estimated_cost_usd=ov_win.summary.estimated_cost_usd,
                branches_idle_cost_usd=br.idle_cost_usd if br else 0.0,
                behavior_supported=beh.supported if beh else False,
                efficiency_supported=eff.tracked if eff else False,
                leaks=[e.to_dict() for e in (leaks_summary.entries if leaks_summary else [])],
            )
            store.save(snap)
    except Exception:
        pass
    coverage_note = _coverage_note(selected_sources, source_health)
    repo_path = _current_repo_path()
    repo_details = [detail for detail in all_details if _path_matches_project(detail, repo_path)]
    recent_commits = collect_recent_commits(
        repo_details,
        project_path=repo_path,
        pricing=pricing,
    )
    dashboard = DashboardData(
        generated_at=current_time,
        scopes=[overview, *tool_scopes],
        comparisons=comparison_data(all_details, current_time, pricing, budget),
        coverage_note=coverage_note,
        config_error=config_error,
        budget_note=_budget_note(budget, pricing, all_details, current_time),
        leaks_summary=leaks_summary,
        regression_summary=regression_summary,
        regression_stdout=regression_stdout,
        source_health=source_health,
        telemetry=build_telemetry_report(paths, now=current_time),
        recent_commits=recent_commits,
        github_url=github_repository(repo_path) if recent_commits else None,
        canvas=build_canvas_snapshot(
            all_details,
            generated_at=current_time,
            pricing=pricing,
            source_health=source_health,
            coverage_note=coverage_note,
        ).to_dict(),
    )
    return _attach_project_policies(dashboard, all_details, pricing)


def _attach_project_policies(
    dashboard: DashboardData,
    all_details: list[SessionDetails],
    pricing: PricingConfig,
) -> DashboardData:
    cache: dict[str, tuple[str, str]] = {}
    scopes: list[DashboardScope] = []
    for scope in dashboard.scopes:
        windows = []
        for window in scope.windows:
            drilldowns = []
            for drilldown in window.project_drilldowns:
                if drilldown.name not in cache:
                    project_details = filter_details_by_project(all_details, drilldown.name)
                    project_path = _project_path_for_details(project_details, drilldown.name)
                    report = collect_policy_findings(
                        project_details,
                        project_path=project_path,
                        pricing=pricing,
                    )
                    if report.findings:
                        cache[drilldown.name] = (
                            policy_output_path(project_path).name,
                            render_policy_block(report),
                        )
                    else:
                        cache[drilldown.name] = ("", "")
                filename, markdown = cache[drilldown.name]
                drilldowns.append(
                    replace(
                        drilldown,
                        policy_filename=filename,
                        policy_markdown=markdown,
                    )
                )
            windows.append(replace(window, project_drilldowns=drilldowns))
        scopes.append(replace(scope, windows=windows))
    return replace(
        dashboard,
        scopes=scopes,
        windows=[window for scope in scopes for window in scope.windows],
    )


def _project_path_for_details(details: list[SessionDetails], fallback_name: str) -> Path:
    for detail in details:
        cwd = (detail.session.cwd or "").strip()
        if not cwd:
            continue
        try:
            return Path(cwd).expanduser().resolve()
        except OSError:
            return Path(cwd).expanduser()
    return Path(fallback_name)


def _load_budget_or_default(paths: Paths) -> tuple[BudgetConfig, str | None]:
    """Read the optional monthly budget, or the unlimited default.

    A malformed ``[budget]`` block is surfaced through the same config_error banner
    as a bad pricing table: same file, same class of hand-edited mistake, same one-
    line answer instead of a traceback.
    """
    try:
        return load_budget_config(paths), None
    except ConfigError as error:
        return BudgetConfig(), f"{error.path}: {error.detail}"


def _budget_note(
    budget: BudgetConfig,
    pricing: PricingConfig,
    details: list[SessionDetails],
    current_time: datetime,
) -> str | None:
    """Compare calendar-month spend to the monthly and per-project budgets.

    The budget is measured against the calendar month, not the rolling 30-day tab:
    a budget is a per-month commitment in someone's calendar terms, and the page
    already shows the rolling figure elsewhere. The banner appears at the warn
    ratio and turns into an over-limit statement once any limit passes.
    """
    month_start = current_time.date().replace(day=1)
    calendar_details = [
        detail
        for detail in details
        if month_start <= local_date(detail.session.created_at, current_time.tzinfo) <= current_time.date()
    ]
    messages: list[str] = []
    if budget.monthly_limit_usd is not None:
        spent = sum(estimate_detail_cost(detail, pricing) for detail in calendar_details)
        limit = budget.monthly_limit_usd
        ratio = spent / limit if limit > 0 else 0.0
        if ratio >= budget.warn_at_ratio:
            if ratio >= 1.0:
                messages.append(
                    f"Over the ${limit:,.2f} monthly budget: ${spent:,.2f} spent this calendar month "
                    f"({ratio:.0%} of limit)."
                )
            else:
                messages.append(
                    f"Approaching the ${limit:,.2f} monthly budget: ${spent:,.2f} spent this calendar month "
                    f"({ratio:.0%} of limit)."
                )
    if budget.project_limits:
        entries = summarize_projects_from_details(calendar_details, pricing)
        for configured_name, limit in budget.project_limits.items():
            if limit is None or limit <= 0:
                continue
            lowered = configured_name.strip().lower()
            matches = [entry for entry in entries if entry.name.strip().lower() == lowered]
            if not matches:
                matches = [entry for entry in entries if Path(entry.name).name.lower() == lowered]
            if not matches:
                continue
            spent = sum(entry.estimated_cost_usd for entry in matches)
            ratio = spent / limit
            if ratio < budget.warn_at_ratio:
                continue
            label = configured_name.strip()
            if ratio >= 1.0:
                messages.append(
                    f"Over the ${limit:,.2f} project budget for {label}: "
                    f"${spent:,.2f} this calendar month ({ratio:.0%} of limit)."
                )
            else:
                messages.append(
                    f"Approaching the ${limit:,.2f} project budget for {label}: "
                    f"${spent:,.2f} this calendar month ({ratio:.0%} of limit)."
                )
    return " ".join(messages) if messages else None


def _coverage_note(sources: list[Source], health: list[SourceHealth] | None = None) -> str | None:
    """Admit to a bounded history read, or stay quiet when nothing was dropped.

    Every source that can drop history reports it here, because a window that
    silently shows a partial history is worse than one that says it is partial.
    Sources are named individually so a reader can tell which of their tools was
    truncated instead of inferring it from a single blended total. The source
    objects come from the ingest pass rather than being rebuilt here, so the
    availability flags and paths are looked up once per run.
    """
    notes = [source.note for source in sources if source.note]
    for item in health or []:
        if item.error:
            notes.append(f"{item.label} could not be read ({item.error}); its sessions are excluded.")
    dropped_by_source: list[str] = []
    total_analyzed = 0
    total_on_disk = 0
    for source in sources:
        if not source.available:
            continue
        try:
            analyzed, total = source.coverage()
        except Exception:
            # Coverage is disclosure. A source that cannot be counted must not stop
            # the dashboard, and claiming a complete history would be a lie, so the
            # source stays silent rather than asserting either way.
            continue
        if not total or analyzed >= total:
            continue
        dropped_by_source.append(f"{source.label} kept {analyzed:,} of {total:,}")
        total_analyzed += analyzed
        total_on_disk += total
    if not dropped_by_source:
        return " ".join(notes) if notes else None
    dropped = total_on_disk - total_analyzed
    listed = "; ".join(dropped_by_source)
    coverage = (
        f"Showing the most recent {total_analyzed:,} of {total_on_disk:,} sessions "
        f"across your tools ({listed}). "
        f"{dropped:,} older session{'s' if dropped != 1 else ''} "
        f"{'are' if dropped != 1 else 'is'} excluded from every total and chart, so All Time is a "
        f"recent-history total rather than a lifetime one. "
        f"Set {ENV_MAX_SESSIONS}=0 to read everything, which takes longer."
    )
    return " ".join([*notes, coverage])


def _build_scope(
    *,
    key: str,
    label: str,
    description: str,
    source: str,
    details: list[SessionDetails],
    pricing: PricingConfig,
    budget: BudgetConfig | None = None,
    now: datetime,
    build_tool_breakdown: bool = False,
) -> DashboardScope:
    today_details = _details_for_last_days(details, 1, now)
    week_details = _details_for_last_days(details, 7, now)
    month_details = _details_for_last_days(details, 30, now)
    # Empty-state copy has to name what the reader is actually looking at:
    # "Use Codex" on the OpenCode tab is simply wrong, and Overview is every
    # tool combined, so no single tool name fits it.
    scope_phrase = label if key != "all" else "your agents"
    # Every range shows the same day, week, rolling and calendar month spend.
    costs = _scope_costs(details, pricing, now)
    windows = [
        _build_window(
            key="day",
            label="Day",
            description="Today’s usage with a direct comparison to yesterday.",
            current_details=today_details,
            previous_details=_details_for_previous_window(details, 1, now),
            current_label="today",
            previous_label="yesterday",
            trend_days=1,
            all_details=details,
            pricing=pricing,
            budget=budget,
            now=now,
            build_tool_breakdown=build_tool_breakdown,
            scope_phrase=scope_phrase,
            costs=costs,
        ),
        _build_window(
            key="week",
            label="Week",
            description="Rolling 7-day totals, recent trend, and the busiest sessions this week.",
            current_details=week_details,
            previous_details=_details_for_previous_window(details, 7, now),
            current_label="last 7 days",
            previous_label="previous 7 days",
            trend_days=7,
            all_details=details,
            pricing=pricing,
            budget=budget,
            now=now,
            build_tool_breakdown=build_tool_breakdown,
            scope_phrase=scope_phrase,
            costs=costs,
        ),
        _build_window(
            key="month",
            label="Month",
            description="Rolling 30-day totals with project concentration and cost pressure.",
            current_details=month_details,
            previous_details=_details_for_previous_window(details, 30, now),
            current_label="last 30 days",
            previous_label="previous 30 days",
            trend_days=30,
            all_details=details,
            pricing=pricing,
            budget=budget,
            now=now,
            build_tool_breakdown=build_tool_breakdown,
            scope_phrase=scope_phrase,
            costs=costs,
        ),
        _build_all_time_window(
            all_details=details,
            pricing=pricing,
            budget=budget,
            now=now,
            build_tool_breakdown=build_tool_breakdown,
            scope_phrase=scope_phrase,
            costs=costs,
        ),
    ]
    return DashboardScope(
        key=key,
        label=label,
        description=description,
        source=source,
        windows=windows,
        activity=yearly_activity(details, now),
    )


def _scope_costs(
    all_details: list[SessionDetails],
    pricing: PricingConfig,
    now: datetime,
) -> CostSummary:
    """Today/week/rolling-month/calendar-month summaries for the cost panel.

    The previous code passed the active window's own summary three times, so every
    window reported the same "today", "week" and "month" number. The calendar
    month is separate because budgets are monthly commitments, not rolling 30-day
    totals.
    """
    today = summarize_details(
        "today", _details_for_last_days(all_details, 1, now), pricing, timezone=now.tzinfo
    )
    week = summarize_details(
        "last 7 days", _details_for_last_days(all_details, 7, now), pricing, timezone=now.tzinfo
    )
    month = summarize_details(
        "last 30 days", _details_for_last_days(all_details, 30, now), pricing, timezone=now.tzinfo
    )
    month_start = now.date().replace(day=1)
    calendar_details = [
        detail
        for detail in all_details
        if month_start <= local_date(detail.session.created_at, now.tzinfo) <= now.date()
    ]
    calendar = summarize_details(
        "this month", calendar_details, pricing, timezone=now.tzinfo
    )
    return summarize_costs_from_details(
        all_details, pricing=pricing, today=today, week=week, month=month, calendar_month=calendar, now=now
    )


def _build_window(
    *,
    key: str,
    label: str,
    description: str,
    current_details: list[SessionDetails],
    previous_details: list[SessionDetails],
    current_label: str,
    previous_label: str,
    trend_days: int,
    all_details: list[SessionDetails],
    pricing: PricingConfig,
    budget: BudgetConfig | None = None,
    now: datetime,
    build_tool_breakdown: bool = False,
    scope_phrase: str = "your agents",
    costs: CostSummary | None = None,
) -> DashboardWindow:
    summary = summarize_details(current_label, current_details, pricing, timezone=now.tzinfo)
    comparison = summarize_compare_from_details(
        current_details,
        previous_details,
        current_label=current_label,
        previous_label=previous_label,
        pricing=pricing,
        current_summary=summary,
        timezone=now.tzinfo,
    )
    insights = summarize_insights_from_details(current_details, pricing=pricing, month=summary, now=now)
    if costs is None:
        costs = _scope_costs(all_details, pricing, now)
    history_source = current_details if current_details else all_details
    daily_points = summarize_daily_from_details(current_details, days=max(trend_days, 1), now=now, pricing=pricing)
    activity_heatmap = summarize_activity_heatmap_from_details(current_details, timezone=now.tzinfo)
    file_impact = summarize_files_from_details(current_details, limit=10)
    behavior = summarize_behavior_from_details(current_details)
    efficiency = summarize_efficiency_from_details(current_details, pricing=pricing)
    outcomes = summarize_outcomes_from_details(current_details)
    context_hygiene = summarize_context_hygiene_from_details(current_details)
    waste = summarize_waste_from_details(current_details, pricing=pricing)
    branches = summarize_branches_from_details(
        current_details,
        pricing=pricing,
        now=now,
        idle_days=DEFAULT_IDLE_BRANCH_DAYS,
    )
    return DashboardWindow(
        wrapped_records=summarize_wrapped_records(current_details, now) if key == "all" else {},
        key=key,
        label=label,
        description=description,
        comparison_label=f"{current_label} vs {previous_label}",
        summary=summary,
        comparison=comparison,
        project_comparison=compare_projects(current_details, pricing),
        projects=summarize_projects_from_details(current_details, pricing)[:10],
        project_cost_change=summarize_project_cost_change(current_details, previous_details, pricing, comparison.cost_delta_usd),
        top_sessions=summarize_top_sessions_from_details(current_details, pricing, limit=10),
        history=summarize_history_from_details(history_source, pricing, limit=10),
        daily_points=daily_points,
        costs=costs,
        insights=insights,
        activity_heatmap=activity_heatmap,
        takeaways=summarize_takeaways(
            summary=summary,
            comparison=comparison,
            costs=costs,
            insights=insights,
            file_impact=file_impact,
            behavior=behavior,
            branches=branches,
            efficiency=efficiency,
        ),
        badges=summarize_badges(summary=summary, daily_points=daily_points, activity_heatmap=activity_heatmap),
        expensive_session=summarize_expensive_session(current_details, pricing),
        work_rhythm=summarize_work_rhythm(daily_points, activity_heatmap, scope_phrase=scope_phrase),
        project_drilldowns=summarize_project_drilldowns_from_details(
            current_details,
            days=max(trend_days, 1),
            now=now,
            pricing=pricing,
            limit=5,
        ),
        file_impact=file_impact,
        behavior=behavior,
        branches=branches,
        providers=summarize_providers_from_details(current_details, pricing),
        efficiency=efficiency,
        tool_efficiency=(
            summarize_tool_efficiency_from_details(current_details, pricing=pricing)
            if build_tool_breakdown
            else []
        ),
        tool_breakdown=(
            summarize_source_breakdown_from_details(current_details, pricing)
            if build_tool_breakdown
            else None
        ),
        tool_daily_points=(
            summarize_source_daily_from_details(
                current_details,
                days=max(trend_days, 1),
                now=now,
                pricing=pricing,
            )
            if build_tool_breakdown
            else None
        ),
        leaks=summarize_leaks(behavior=behavior, branches=branches, efficiency=efficiency),
        runway=summarize_runway(
            summarize_daily_from_details(all_details, days=7, now=now, pricing=pricing),
            costs=costs,
            budget=budget,
            now=now,
        ),
        efficiency_trend=summarize_efficiency_trend(current_details, pricing=pricing, now=now),
        outcomes=outcomes,
        context_hygiene=context_hygiene,
        waste=waste,
    )


def _build_all_time_window(
    *,
    costs: CostSummary,
    all_details: list[SessionDetails],
    pricing: PricingConfig,
    budget: BudgetConfig | None = None,
    now: datetime,
    build_tool_breakdown: bool = False,
    scope_phrase: str = "your agents",
) -> DashboardWindow:
    summary = summarize_details("all time", all_details, pricing, timezone=now.tzinfo)
    recent_details = _details_for_last_days(all_details, 30, now)
    previous_details = _details_for_previous_window(all_details, 30, now)
    comparison = summarize_compare_from_details(
        recent_details,
        previous_details,
        current_label="recent 30 days",
        previous_label="prior 30 days",
        pricing=pricing,
        timezone=now.tzinfo,
    )
    insights = summarize_insights_from_details(all_details, pricing=pricing, month=summary, now=now)
    trend_days = _all_time_trend_days(all_details, now)
    trend_details = _details_for_last_days(all_details, trend_days, now)
    daily_points = summarize_daily_from_details(trend_details, days=trend_days, now=now, pricing=pricing)
    activity_heatmap = summarize_activity_heatmap_from_details(all_details, timezone=now.tzinfo)
    file_impact = summarize_files_from_details(all_details, limit=10)
    behavior = summarize_behavior_from_details(all_details)
    efficiency = summarize_efficiency_from_details(all_details, pricing=pricing)
    outcomes = summarize_outcomes_from_details(all_details)
    context_hygiene = summarize_context_hygiene_from_details(all_details)
    waste = summarize_waste_from_details(all_details, pricing=pricing)
    branches = summarize_branches_from_details(
        all_details,
        pricing=pricing,
        now=now,
        idle_days=DEFAULT_IDLE_BRANCH_DAYS,
    )
    return DashboardWindow(
        key="all",
        wrapped_records=summarize_wrapped_records(all_details, now),
        label="All Time",
        description=f"All recorded sessions. Trend charts cover the last {trend_days} days so the page stays readable.",
        comparison_label="recent 30 days vs prior 30 days",
        summary=summary,
        comparison=comparison,
        project_comparison=compare_projects(all_details, pricing),
        projects=summarize_projects_from_details(all_details, pricing)[:10],
        top_sessions=summarize_top_sessions_from_details(all_details, pricing, limit=10),
        history=summarize_history_from_details(all_details, pricing, limit=10),
        daily_points=daily_points,
        costs=costs,
        insights=insights,
        activity_heatmap=activity_heatmap,
        takeaways=summarize_takeaways(
            summary=summary,
            comparison=comparison,
            costs=costs,
            insights=insights,
            file_impact=file_impact,
            behavior=behavior,
            branches=branches,
            efficiency=efficiency,
        ),
        badges=summarize_badges(summary=summary, daily_points=daily_points, activity_heatmap=activity_heatmap),
        expensive_session=summarize_expensive_session(all_details, pricing),
        work_rhythm=summarize_work_rhythm(daily_points, activity_heatmap, scope_phrase=scope_phrase),
        project_drilldowns=summarize_project_drilldowns_from_details(
            all_details,
            days=trend_days,
            now=now,
            pricing=pricing,
            limit=5,
        ),
        file_impact=file_impact,
        behavior=behavior,
        branches=branches,
        providers=summarize_providers_from_details(all_details, pricing),
        efficiency=efficiency,
        tool_efficiency=(
            summarize_tool_efficiency_from_details(all_details, pricing=pricing)
            if build_tool_breakdown
            else []
        ),
        tool_breakdown=(
            summarize_source_breakdown_from_details(all_details, pricing)
            if build_tool_breakdown
            else None
        ),
        tool_daily_points=(
            summarize_source_daily_from_details(
                all_details,
                days=trend_days,
                now=now,
                pricing=pricing,
            )
            if build_tool_breakdown
            else None
        ),
        leaks=summarize_leaks(behavior=behavior, branches=branches, efficiency=efficiency),
        runway=summarize_runway(
            summarize_daily_from_details(all_details, days=7, now=now, pricing=pricing),
            costs=costs,
            budget=budget,
            now=now,
        ),
        efficiency_trend=summarize_efficiency_trend(all_details, pricing=pricing, now=now),
        outcomes=outcomes,
        context_hygiene=context_hygiene,
        waste=waste,
    )


def _details_for_last_days(details: list[SessionDetails], days: int, now: datetime) -> list[SessionDetails]:
    safe_days = max(days, 1)
    end_day = now.date()
    start_day = end_day - timedelta(days=safe_days - 1)
    return _filter_details_between(details, start_day, end_day, now)


def _details_for_previous_window(details: list[SessionDetails], days: int, now: datetime) -> list[SessionDetails]:
    safe_days = max(days, 1)
    end_day = now.date() - timedelta(days=safe_days)
    start_day = end_day - timedelta(days=safe_days - 1)
    return _filter_details_between(details, start_day, end_day, now)


def _filter_details_between(
    details: list[SessionDetails],
    start_day,
    end_day,
    now: datetime,
) -> list[SessionDetails]:
    return [
        detail
        for detail in details
        if start_day <= local_date(detail.session.created_at, now.tzinfo) <= end_day
    ]


def _all_time_trend_days(details: list[SessionDetails], now: datetime) -> int:
    if not details:
        return 30
    # Daily buckets end today. Include the quiet days since the last session.
    oldest_day = min(local_date(detail.session.created_at, now.tzinfo) for detail in details)
    span_days = (now.date() - oldest_day).days + 1
    return min(max(span_days, 1), 90)


def _write_dashboard_output(content: str, output_path: Path | None = None) -> Path:
    """Write the dashboard to a stable path so it can be reopened and refreshed.

    Overwriting in place is what makes a refresh work: the browser tab keeps the
    same URL, and browsers re-read the file on reload rather than serving the
    cached copy that a new random filename would have avoided.
    """
    target = output_path or Paths.discover().dashboard_file
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content + ("" if content.endswith("\n") else "\n"), encoding="utf-8")
    return target


def _open_desktop(target: str | Path) -> int:
    try:
        launch_window(target)
    except OSError as exc:
        print(f"Could not open Agenting Desk: {exc}")
        print("Use --browser to use a browser explicitly.")
        return 1
    from .shortcuts import ensure_shortcut

    try:
        ensure_shortcut()
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Could not create Agenting Desk shortcut: {exc}", file=sys.stderr)
    print("Opened Agenting Desk in a desktop window.")
    return 0


def _open_report_in_browser(path: Path) -> bool:
    """Open the dashboard, defeating the browser's copy of a previous run.

    Now that the path is stable, a plain ``file://`` open can be served straight
    from the browser cache, which would show last run's numbers. The file's mtime
    rides along as a query string so a changed file always means a changed URL,
    while an unchanged file still opens the tab that is already there.
    """
    uri = path.resolve().as_uri()
    try:
        version = path.stat().st_mtime_ns
    except OSError:
        version = 0
    return bool(webbrowser.open(f"{uri}?v={version}"))


if __name__ == "__main__":
    raise SystemExit(main())
