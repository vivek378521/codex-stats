from __future__ import annotations

import base64
import gzip
import json
import math
import textwrap
from collections import defaultdict
from datetime import date
from html import escape
from pathlib import Path
from typing import Any

from .canvas import empty_canvas_snapshot
from .metrics import DEFAULT_IDLE_BRANCH_DAYS, UNIDENTIFIED_VENDOR_LABEL
from .models import (
    CommitSession,
    DashboardData,
    DashboardScope,
    DashboardWindow,
    FileImpactEntry,
    HeatmapCell,
    ProjectDrilldown,
    RecentCommit,
    SessionDrilldown,
)
from .overview import icon, overview
from .personal import comparison, personal, personality
from .sources import source_label
from .telemetry import TelemetryReport

SOURCE_CHART_COLORS: dict[str, str] = {
    "codex": "#505df0",
    "opencode": "#d46a26",
    "claude": "#9357da",
    "hermes": "#c54183",
    "dsh": "#0c9888",
}

WRAPPED_PYPI_URL = "https://pypi.org/project/codex-stats/"


def _wrapped_payload(dashboard: DashboardData) -> dict[str, Any]:
    overview = next((scope for scope in dashboard.scopes if scope.key == "overview"), None)
    if overview is None:
        overview = next((scope for scope in dashboard.scopes if scope.windows), None)
    all_time = None
    if overview is not None:
        all_time = next((window for window in overview.windows if window.key == "all"), None)
    if all_time is None:
        return {
            "personality": None,
            "totalTokens": 0,
            "sessions": 0,
            "requests": 0,
            "estimatedCost": 0.0,
            "topModel": "",
            "topProject": "",
            "topProjectTokens": 0,
            "longestStreakDays": 0,
            "peakDay": "",
            "peakHour": "",
            "tools": [],
            "pypiUrl": WRAPPED_PYPI_URL,
            "generatedAt": dashboard.generated_at.isoformat(),
        }
    summary = all_time.summary
    top_project = all_time.projects[0] if all_time.projects else None
    tools = [
        {"label": entry.name, "tokens": entry.total_tokens}
        for entry in (all_time.tool_breakdown or [])
        if entry.total_tokens > 0
    ][:5]
    return {
        "personality": personality(all_time),
        "totalTokens": summary.total_tokens,
        "sessions": summary.sessions,
        "requests": summary.requests,
        "estimatedCost": round(summary.estimated_cost_usd, 2),
        "topModel": summary.top_model or "",
        "topProject": top_project.name if top_project else "",
        "topProjectTokens": top_project.total_tokens if top_project else 0,
        "longestStreakDays": summary.longest_active_streak_days,
        "peakDay": all_time.work_rhythm.peak_day or "",
        "peakHour": all_time.work_rhythm.peak_hour or "",
        "tools": tools,
        "pypiUrl": WRAPPED_PYPI_URL,
        "generatedAt": dashboard.generated_at.isoformat(),
    }


CANVAS_COMPRESSION_THRESHOLD = 512_000


def _json_for_script(value: Any) -> str:
    """Serialize JSON so it cannot terminate the surrounding <script> block.

    Model names, branch names and project paths are user-controlled. A raw
    ``</script>`` inside any of them closes the block and turns the remainder of
    the label into executable HTML, so the characters that can open a tag are
    escaped. This stays valid JSON and JSON.parse-compatible.
    """
    return (
        json.dumps(value, separators=(",", ":"))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _compress_svg_assets(assets: dict[str, str]) -> dict[str, str]:
    """Shrink export SVGs before embedding them in the page.

    The page carries one SVG per window for offline downloads; the charts are
    attribute-heavy and compress to roughly a tenth of their size, so the payload
    is shipped gzip-then-base64 and inflated in the browser only when an export is
    actually requested. One window's charts stay cold on disk in the page source.
    """
    return {
        name: base64.b64encode(gzip.compress(svg.encode("utf-8"), mtime=0)).decode("ascii")
        for name, svg in assets.items()
    }


def _active_day_count(window: DashboardWindow) -> int:
    return sum(1 for point in window.daily_points if point.total_tokens > 0)


def _default_dashboard_view(
    scopes: list[DashboardScope],
    range_keys: list[str],
) -> tuple[str, str]:
    """Pick the landing view: the narrowest window that can actually show a trend.

    Hardcoding "Today" is the wrong default for this dashboard. A single day
    cannot draw the trend line, so a Today landing spends its whole first screen
    on empty states ("No trend yet", "Nothing to rank yet", "No activity map yet")
    for a view that looks broken rather than new. Three sessions on one afternoon
    is not a usage pattern.

    So the landing view is the narrowest window with activity on at least two
    distinct days, which is the minimum for a trend to exist. ``range_keys`` is
    already ordered narrowest first, so the first window that clears that bar is
    the most specific one worth showing, and Today stays one click away for
    anyone who does want it.

    Within the chosen window the scope with the most sessions wins, which keeps
    the combined Overview as the landing tab whenever it has anything to show
    and falls back to the busiest single tool when it does not.
    """
    fallback: tuple[str, str] | None = None
    for window_key in range_keys:
        best_scope_key = ""
        best_sessions = 0
        best_active_days = 0
        for scope in scopes:
            for window in scope.windows:
                if window.key != window_key or window.summary.sessions <= best_sessions:
                    continue
                best_sessions = window.summary.sessions
                best_scope_key = scope.key
                best_active_days = _active_day_count(window)
        if not best_scope_key:
            continue
        if fallback is None:
            fallback = (best_scope_key, window_key)
        if best_active_days >= 2:
            return best_scope_key, window_key
    # Every window with data is a single day, so there is no trend to show
    # anywhere. Fall back to the narrowest window that has anything in it.
    if fallback is not None:
        return fallback
    # Nothing recorded anywhere: use the first tabs rather than rendering a page
    # with no active section.
    return (scopes[0].key if scopes else ""), (range_keys[0] if range_keys else "")


def _format_telemetry_panel(report: TelemetryReport | None) -> str:
    if report is None:
        return ""
    cards: list[str] = []
    for item in report.harnesses:
        profile = item.profile
        rows = "".join(
            f"<dt>{escape(label)}</dt><dd>{escape(value)}</dd>"
            for label, value in (
                ("Default", profile.default),
                ("Sends to", "; ".join(profile.destinations)),
                ("Data", "; ".join(profile.categories)),
                ("Prompts and code", profile.content),
                ("Opt out", profile.opt_out),
                ("Caveat", profile.caveat),
            )
        )
        here = textwrap.shorten(item.local_summary.split(";")[0], width=96, placeholder="…")
        settings = "".join(
            f"<li><code>{escape(setting.name)}</code> = {escape(setting.value)} "
            f"<span class=\"telemetry-muted\">({escape(setting.location)}, {escape(setting.state)})</span></li>"
            for setting in item.settings
        )
        observations = "".join(
            f"<li><strong>{escape(observation.label)}:</strong> {escape(observation.detail)}</li>"
            for observation in item.observations
        )
        evidence = "".join(
            f'<li><a href="{escape(source.url)}" target="_blank" rel="noreferrer">{escape(source.title)}</a> '
            f'<span class="telemetry-muted">— {escape(source.kind)}: {escape(source.detail)}</span></li>'
            for source in profile.evidence
        )
        details = "".join(
            section
            for heading, content in (
                ("Local settings", settings),
                ("Observed on this machine", observations),
                ("Sources", evidence),
            )
            if content
            for section in (
                f'<div class="telemetry-subsection"><h4>{heading}</h4><ul>{content}</ul></div>',
            )
        )
        cards.append(
            '<article class="telemetry-card">'
            f"<h3>{escape(profile.label)} <span class=\"telemetry-default\">{escape(profile.default)}</span></h3>"
            f"<p class=\"telemetry-line\">{escape(profile.summary)}</p>"
            f"<p class=\"telemetry-here\"><strong>Here:</strong> {escape(here)}</p>"
            f"<p class=\"telemetry-line\"><strong>Opt out:</strong> <code>{escape(profile.opt_out_short)}</code></p>"
            f'<details class="telemetry-more"><summary>Details and sources</summary><dl class="telemetry-dl">{rows}</dl>{details}</details>'
            "</article>"
        )
    return (
        '<details class="coverage-note telemetry-panel">'
        "<summary>Telemetry and privacy: the short version, per harness</summary>"
        '<p class="telemetry-intro">Expand a card for exact settings and sources. '
        "codex-stats does not upload this report.</p>"
        f'<div class="telemetry-grid">{"".join(cards)}</div>'
        '<div class="telemetry-actions">'
        '<button class="action-button" type="button" data-action="download-telemetry-json">Download JSON report</button>'
        '<button class="action-button" type="button" data-action="download-telemetry-md">Download Markdown report</button>'
        "</div>"
        "</details>"
    )


def format_dashboard_html(
    dashboard: DashboardData, *, leaderboard: dict[str, Any] | None = None, demo: bool = False
) -> str:
    page_title = "codex-stats demo" if demo else "Agent Stats Dashboard"
    demo_note = (
        '<p>Demo with fictional sessions · <a href="./index.html#install">Get codex-stats</a></p>'
        if demo else ""
    )
    generated_at = dashboard.generated_at.strftime("%Y-%m-%d %H:%M %Z")
    scopes = list(dashboard.scopes)
    windows = list(dashboard.windows)
    tab_label_overrides = {
        "day": "Today",
        "week": "Last 7 Days",
        "month": "Last 30 Days",
        "all": "All Time",
    }
    range_keys: list[str] = []
    for window in windows:
        if window.key not in range_keys:
            range_keys.append(window.key)
    default_scope_key, default_window_key = _default_dashboard_view(scopes, range_keys)
    scope_options = "".join(
        f'<option value="{escape(scope.key)}">{"All agents" if scope.key == "overview" else escape(scope.label)}</option>'
        for scope in scopes
    )
    range_buttons = "".join(
        f'<button class="tab-button{" is-active" if window_key == default_window_key else ""}" type="button" data-window-button="{escape(window_key)}">{escape(tab_label_overrides.get(window_key, window_key))}</button>'
        for window_key in range_keys
    )
    coverage_note_html = ""
    if dashboard.coverage_note:
        # Rendered once, above the tabs, rather than inside every window: a
        # bounded read qualifies every number on the page no matter which tab is
        # open, so repeating it per window would say the same thing 20 times and
        # still be missed whenever it scrolled out of the active hero.
        coverage_note_html = (
            '<div class="coverage-note" role="status">'
            f"<strong>Partial history.</strong> {escape(dashboard.coverage_note)}"
            "</div>"
        )
    config_error_html = ""
    if dashboard.config_error:
        # Stated above the metrics for the same reason the coverage note is: it
        # qualifies every price on the page. Without it a reader would take the
        # stock rates for the ones they set by hand.
        config_error_html = (
            '<div class="coverage-note config-error" role="status">'
            f"<strong>Your config.toml was ignored.</strong> {escape(dashboard.config_error)} "
            "Every cost on this page uses the built-in rate table instead."
            "</div>"
        )
    budget_html = ""
    if dashboard.budget_note:
        over = "Over the" in dashboard.budget_note
        budget_html = (
            f'<div class="coverage-note budget-note{" budget-over" if over else ""}" role="status">'
            f"<strong>{'Over budget.' if over else 'Watch the budget.'}</strong> {escape(dashboard.budget_note)}"
            "</div>"
        )
    regression_html = ""
    if dashboard.regression_stdout:
        items = ''.join(f'<li>{escape(x)}</li>' for x in dashboard.regression_stdout)
        regression_html = f'<div class="coverage-note diagnostic-note" role="status"><strong>Regression</strong><ul style="margin:4px 0 0 18px">{items}</ul></div>'
    leaks_banner_html = ""
    if dashboard.leaks_summary and dashboard.leaks_summary.has_leaks:
        items = ''.join(f'<li>{escape(e.description)}</li>' for e in dashboard.leaks_summary.entries[:5])
        leaks_banner_html = f'<div class="coverage-note diagnostic-note" role="status"><strong>Top leaks</strong><ul style="margin:4px 0 0 18px">{items}</ul></div>'
    source_health_html = ""
    if dashboard.source_health:
        health_items = []
        for item in dashboard.source_health:
            if item.error:
                status = f"failed: {item.error}"
            elif not item.available:
                status = f"not found at {item.path}"
            elif item.sessions == 0:
                status = f"no sessions found at {item.path}"
            else:
                status = f"{item.sessions:,} session{'s' if item.sessions != 1 else ''}"
            note = f" — {item.note}" if item.note else ""
            health_items.append(
                f"<li><strong>{escape(item.label)}</strong> {escape(status + note)}</li>"
            )
        source_health_html = (
            '<details class="coverage-note source-health">'
            "<summary>Data sources</summary>"
            f"<ul style=\"margin:4px 0 0 18px\">{''.join(health_items)}</ul>"
            "</details>"
        )
    telemetry_html = _format_telemetry_panel(dashboard.telemetry)
    recent_commits_html = _format_recent_commits(dashboard.recent_commits, dashboard.github_url)
    scope_sections = "".join(
        "".join(
            _format_dashboard_window_section(
                window,
                is_active=scope.key == default_scope_key and window.key == default_window_key,
                scope_key=scope.key,
                scope_label=scope.label,
            )
            for window in scope.windows
        )
        for scope in scopes
    )
    assets_json = _json_for_script(
        {
            f"{scope.key}-{window.key}": _compress_svg_assets(format_dashboard_svg_assets(window, scope_label=scope.label))
            for scope in scopes
            for window in scope.windows
        }
    )
    summaries_json = _json_for_script(
        {
            f"{scope.key}-{window.key}": _format_window_copy_summary(window, scope_label=scope.label)
            for scope in scopes
            for window in scope.windows
        }
    )
    if dashboard.telemetry is not None:
        telemetry_json = _json_for_script(dashboard.telemetry.to_json())
        telemetry_markdown = _json_for_script(dashboard.telemetry.to_markdown())
    else:
        telemetry_json = _json_for_script("")
        telemetry_markdown = _json_for_script("")
    wrapped_json = _json_for_script({**_wrapped_payload(dashboard), "demo": demo})
    wrapped_css = _format_wrapped_css()
    wrapped_dialog = _format_wrapped_dialog(demo=demo)
    wrapped_script = _format_wrapped_script(wrapped_json)
    wrapped_button = (
        '<button class="action-button wrapped-open-button" type="button" data-action="open-wrapped">'
        f'{icon("Wrapped")}Token Wrapped</button>'
    )
    policy_dialog = _format_policy_dialog()
    leaderboard_json = "null"
    leaderboard_button = ""
    leaderboard_dialog = ""
    if leaderboard:
        leaderboard_json = _json_for_script(leaderboard)
        leaderboard_button = (
            '<button class="action-button primary" type="button" data-action="submit-leaderboard">'
            "Submit to Leaderboard</button>"
        )
        leaderboard_dialog = _format_leaderboard_dialog()
    personal_sections = "".join(personal(scope, dashboard.generated_at.date()) for scope in scopes)
    css = Path(__file__).with_name("overview.css").read_text(encoding="utf-8")
    css += Path(__file__).with_name("personal.css").read_text(encoding="utf-8")
    script = Path(__file__).with_name("overview.js").read_text(encoding="utf-8")
    script += Path(__file__).with_name("personal.js").read_text(encoding="utf-8")
    canvas_css = Path(__file__).with_name("canvas.css").read_text(encoding="utf-8")
    canvas_js = Path(__file__).with_name("canvas.js").read_text(encoding="utf-8")
    canvas_js = canvas_js.replace("</script", "<\\/script").replace("<script", "<\\u0073cript")
    canvas_payload = dashboard.canvas or empty_canvas_snapshot(
        generated_at=dashboard.generated_at
    ).to_dict()
    insights_json = _json_for_script(dashboard.comparisons or {})
    insights_js = Path(__file__).with_name("insights.js").read_text(encoding="utf-8")
    canvas_json = _json_for_script(canvas_payload)
    if len(canvas_json) >= CANVAS_COMPRESSION_THRESHOLD:
        packed = gzip.compress(canvas_json.encode(), compresslevel=2, mtime=0)
        canvas_json = json.dumps(base64.b64encode(packed).decode("ascii"))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{page_title}</title>
  <script>
    (() => {{
      let theme;
      try {{ theme = localStorage.getItem("codex-stats-theme"); }} catch {{}}
      document.documentElement.dataset.theme = theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    }})();
  </script>
  <style>
    :root {{
      --bg: #f5f7fc;
      --bg-deep: #eef1f8;
      --panel: #fff;
      --panel-strong: #fff;
      --ink: #131b34;
      --muted: #626f87;
      --line: #dfe4ef;
      --accent: #4855e7;
      --accent-2: #6741ce;
      --good: #087e68;
      --warn: #ae5300;
      --shadow: 0 2px 4px #1b234005;
      --focus: #6874ff;
      --font-display: var(--font-data);
      --font-data: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto,
        "Helvetica Neue", Arial, sans-serif;
      color-scheme: light;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      color: var(--ink);
      font-family: var(--font-data);
      font-variant-numeric: tabular-nums;
      background: var(--bg);
      min-height: 100vh;
    }}
    .page, .mast-inner {{
      width: min(1800px, calc(100% - 48px));
      margin: 0 auto;
    }}
    .page {{ padding: 32px 0 48px; }}
    h1 {{ margin: 0; font-size: clamp(1.5rem, 3vw, 2rem); letter-spacing: -.04em; }}
    h1, h2, h3, .window-title strong,
    .spotlight-card h3, .empty-showcase strong {{
      font-family: var(--font-display);
      font-variant-numeric: normal;
    }}
    button {{
      border: 0;
      border-radius: 999px;
      cursor: pointer;
      font: inherit;
      transition: transform 160ms ease, box-shadow 160ms ease, background 160ms ease;
    }}
    body[data-view="visual"] [data-view="stats"] {{ display: none; }}
    body[data-view="stats"] [data-view="visual"] {{ display: none; }}
    .usage-summary {{ display: none; overflow-wrap: anywhere; }}
    .cost-change {{ margin-top: 16px; }}
    .cost-change summary {{ cursor: pointer; line-height: 1.6; }}
    .cost-change summary strong {{ text-decoration: underline; text-underline-offset: 3px; }}
    .cost-change table {{ margin-top: 12px; }}
    .window.is-active .usage-summary, .window.is-active .usage-summary * {{ animation: none !important; }}
    @media screen {{
      body[data-view="summary"] .usage-summary {{ display: block; }}
      body[data-view="summary"] .window .grid > :not(.usage-summary),
      body[data-view="summary"] .diagnostic-note,
      body[data-view="summary"] .recent-commits-panel,
      body[data-view="visual"] .search-field,
      body[data-view="summary"] .search-field {{ display: none; }}
    }}
    /* Charts are hidden in Stats, so the remaining cards should use the full
       width instead of leaving half an empty grid column behind. */
    body[data-view="stats"] .chart-grid {{ grid-template-columns: minmax(0, 1fr); }}
    .search-field {{
      position: relative;
      display: flex;
      align-items: center;
      flex: 1 1 240px;
      max-width: 320px;
      min-width: 200px;
      margin-left: auto;
    }}
    .search-icon {{
      position: absolute;
      left: 13px;
      display: flex;
      color: var(--muted);
      pointer-events: none;
    }}
    .search-input {{
      width: 100%;
      min-width: 0;
      height: 40px;
      padding: 0 14px 0 36px;
      border: 1px solid var(--line);
      border-radius: 999px;
      background: var(--panel-strong);
      color: var(--ink);
      font: inherit;
    }}
    .actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      justify-content: flex-end;
    }}
    .action-group {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      justify-content: flex-end;
    }}
    .action-button {{
      min-height: 40px;
      padding: 0 15px;
      background: var(--panel-strong);
      color: var(--ink);
      border: 1px solid var(--line);
      font-size: 0.92rem;
      font-weight: 600;
      white-space: nowrap;
    }}
    .action-button.primary {{
      background: var(--accent-2);
      color: #fff;
    }}
    .export-wrap {{
      position: relative;
    }}
    .export-menu {{
      position: absolute;
      right: 0;
      top: calc(100% + 10px);
      width: min(290px, 82vw);
      background: white;
      max-height: 65vh;
      overflow-y: auto;
      border: 1px solid var(--line);
      border-radius: 18px;
      box-shadow: var(--shadow);
      padding: 10px;
      display: none;
      z-index: 10;
    }}
    .export-menu.is-open {{
      display: block;
    }}
    .export-item {{
      width: 100%;
      text-align: left;
      padding: 12px 13px;
      border-radius: 14px;
      background: transparent;
      border: 0;
      color: var(--ink);
    }}
    .export-item:hover {{
      background: rgba(15,118,110,0.08);
    }}
    .export-item strong {{
      display: block;
      font-size: 0.95rem;
      margin-bottom: 2px;
    }}
    .export-item span {{
      color: var(--muted);
      font-size: 0.87rem;
      line-height: 1.4;
    }}
    button:hover {{
      transform: translateY(-1px);
    }}
    .recent-commits-panel {{
      margin-top: 18px;
      padding: 18px 20px;
    }}
    .recent-commits-head {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px 18px;
      align-items: flex-end;
      justify-content: space-between;
    }}
    .recent-commits-head h2 {{
      margin: 0;
      font-size: 1.15rem;
    }}
    .recent-commits-head .panel-hint {{
      margin: 0;
      max-width: 54ch;
    }}
    .commit-list {{
      display: grid;
      gap: 0;
      margin-top: 12px;
    }}
    .commit-item {{
      border-top: 1px solid var(--line);
    }}
    .commit-item:first-child {{
      border-top: 0;
    }}
    .commit-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px 14px;
      align-items: baseline;
      width: 100%;
      padding: 10px 6px;
      border: 0;
      border-radius: 12px;
      background: transparent;
      color: inherit;
      font: inherit;
      text-align: left;
    }}
    button.commit-row {{
      cursor: pointer;
    }}
    button.commit-row:hover {{
      background: rgba(80, 93, 240, 0.06);
      transform: none;
    }}
    .commit-id {{
      min-width: 116px;
      color: var(--accent-2);
      font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
      font-size: 12px;
    }}
    .commit-id span {{
      display: block;
      margin-top: 2px;
      color: var(--muted);
      font-family: inherit;
      font-size: 11px;
    }}
    .commit-subject {{
      flex: 1 1 260px;
      min-width: 0;
      font-weight: 600;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }}
    .commit-cost {{
      margin-left: auto;
      text-align: right;
    }}
    .commit-cost strong {{
      display: block;
      font-size: 1rem;
    }}
    .commit-cost span {{
      display: block;
      color: var(--muted);
      font-size: 11px;
      margin-top: 2px;
    }}
    .commit-expand-label {{
      color: var(--accent) !important;
      font-weight: 700;
    }}
    .commit-sessions {{
      display: grid;
      gap: 4px;
      margin: 0 0 10px;
      padding: 4px 14px 8px;
      border-left: 2px solid rgba(80, 93, 240, 0.22);
    }}
    .commit-sessions[hidden] {{
      display: none;
    }}
    .commit-session {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px 16px;
      align-items: flex-start;
      padding: 9px 0;
      border-top: 1px solid var(--line);
    }}
    .commit-session:first-child {{
      border-top: 0;
    }}
    .commit-session-main {{
      flex: 1 1 300px;
      min-width: 0;
    }}
    .commit-session-meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 4px 10px;
      color: var(--muted);
      font-size: 11px;
    }}
    .commit-session-meta code {{
      color: var(--accent-2);
    }}
    .commit-session-main p {{
      margin: 5px 0 0;
      font-size: 12.5px;
      line-height: 1.45;
    }}
    .commit-session-cost {{
      margin-left: auto;
      text-align: right;
    }}
    .commit-session-cost strong {{
      display: block;
      font-size: 0.95rem;
    }}
    .commit-session-cost span {{
      display: block;
      margin-top: 2px;
      color: var(--muted);
      font-size: 11px;
    }}
    .copy-feedback {{
      color: var(--muted);
      font-size: 0.82rem;
      font-weight: 600;
      flex-basis: 100%;
      min-height: 1.2em;
      text-align: right;
    }}
    .copy-feedback:empty {{
      display: none;
    }}
    .window {{
      display: none;
      margin-top: 22px;
    }}
    .window.is-active {{
      display: block;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(12, minmax(0, 1fr));
      gap: 18px;
    }}
    .panel {{
      grid-column: span 12;
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 16px;
      box-shadow: var(--shadow);
      padding: 22px;
      backdrop-filter: blur(10px);
    }}
    .panel.hero-panel {{
      padding-bottom: 26px;
    }}
    .section-kicker {{
      margin: 0 0 10px;
      color: var(--accent-2);
      text-transform: uppercase;
      letter-spacing: 0.12em;
      font-size: 0.72rem;
      font-weight: 700;
    }}
    .window-title {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      justify-content: space-between;
      align-items: end;
    }}
    .window-title p {{
      margin: 10px 0 0;
      color: var(--muted);
      max-width: 64ch;
      line-height: 1.55;
    }}
    .delta-badge {{
      padding: 10px 14px;
      border-radius: 999px;
      background: rgba(255,255,255,0.72);
      border: 1px solid var(--line);
      font-weight: 700;
      white-space: nowrap;
    }}
    .metric-grid {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 16px;
      margin-top: 20px;
    }}
    .headline-band {{
      margin-top: 18px;
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: center;
      justify-content: space-between;
      padding: 16px 18px;
      background: linear-gradient(135deg, rgba(15,118,110,0.10), rgba(180,83,9,0.08));
      border: 1px solid var(--line);
      border-radius: 18px;
    }}
    .headline-band strong {{
      font-size: 1.08rem;
      line-height: 1.35;
    }}
    .headline-band span {{
      color: var(--muted);
      font-size: 0.92rem;
    }}
    .badge-row {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-top: 14px;
    }}
    .coverage-note {{
      margin-top: 24px;
      padding: 14px 16px;
      border-radius: 12px;
      border: 1px solid rgba(212, 106, 38, 0.32);
      background: rgba(212, 106, 38, 0.08);
      color: var(--ink);
      font-size: 0.92rem;
      line-height: 1.5;
    }}
    .coverage-note strong {{
      color: var(--warn);
    }}
    .telemetry-panel {{
      border-color: rgba(80, 93, 240, 0.32);
      background: rgba(80, 93, 240, 0.07);
    }}
    .telemetry-panel > summary {{
      cursor: pointer;
      font-weight: 700;
    }}
    .telemetry-panel .telemetry-intro {{
      color: var(--muted);
      font-size: 0.82rem;
      margin: 10px 0 14px;
    }}
    .telemetry-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(320px, 100%), 1fr));
      gap: 12px;
    }}
    .telemetry-card {{
      background: rgba(255, 255, 255, 0.78);
      border: 1px solid var(--line);
      border-radius: 10px;
      padding: 14px 16px;
    }}
    .telemetry-card h3 {{
      margin: 0 0 6px;
      font-size: 1rem;
    }}
    .telemetry-default {{
      color: var(--muted);
      font-size: 0.72rem;
      font-weight: 500;
      text-transform: uppercase;
    }}
    .telemetry-line {{
      margin: 0 0 6px;
    }}
    .telemetry-line code {{
      background: rgba(72, 53, 36, 0.07);
      border-radius: 4px;
      padding: 1px 4px;
    }}
    .telemetry-here {{
      color: var(--ink);
      margin: 0 0 6px;
    }}
    .telemetry-dl {{
      display: grid;
      grid-template-columns: 120px 1fr;
      gap: 4px 10px;
      margin: 0;
      font-size: 0.82rem;
    }}
    .telemetry-dl dt {{
      color: var(--muted);
      font-weight: 600;
    }}
    .telemetry-dl dd {{
      margin: 0;
      overflow-wrap: anywhere;
    }}
    .telemetry-more {{
      border-top: 1px solid var(--line);
      font-size: 0.8rem;
      margin-top: 10px;
      padding-top: 8px;
    }}
    .telemetry-more summary {{
      cursor: pointer;
    }}
    .telemetry-subsection h4 {{
      color: var(--muted);
      font-size: 0.74rem;
      margin: 10px 0 2px;
      text-transform: uppercase;
    }}
    .telemetry-subsection ul {{
      margin: 0 0 0 18px;
      overflow-wrap: anywhere;
    }}
    .telemetry-muted {{
      color: var(--muted);
    }}
    .telemetry-actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 14px;
    }}
    .config-error {{
      border-color: rgba(185, 28, 28, 0.32);
      background: rgba(185, 28, 28, 0.07);
    }}
    .config-error strong {{
      color: #b91c1c;
    }}
    .budget-note {{
      border-color: rgba(202, 138, 4, 0.36);
      background: rgba(202, 138, 4, 0.08);
    }}
    .budget-note strong {{
      color: #a16207;
    }}
    .budget-over {{
      border-color: rgba(185, 28, 28, 0.36);
      background: rgba(185, 28, 28, 0.08);
    }}
    .budget-over strong {{
      color: #b91c1c;
    }}
    .summary-badge {{
      padding: 10px 14px;
      border-radius: 999px;
      background: rgba(255,255,255,0.76);
      border: 1px solid var(--line);
      font-size: 0.9rem;
      color: var(--ink);
    }}
    .summary-badge strong {{
      margin-right: 6px;
    }}
    .spotlight-card {{
      margin-top: 16px;
      padding: 18px;
      border-radius: 18px;
      background: linear-gradient(135deg, rgba(180,83,9,0.11), rgba(15,118,110,0.09));
      border: 1px solid var(--line);
      display: grid;
      grid-template-columns: 1.2fr 0.8fr;
      gap: 14px;
      align-items: end;
    }}
    .spotlight-card h3 {{
      margin: 0 0 6px;
      font-size: 1rem;
    }}
    .spotlight-card p {{
      margin: 0;
      color: var(--muted);
      line-height: 1.5;
    }}
    .spotlight-kpis {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 10px;
    }}
    .spotlight-kpi {{
      background: rgba(255,255,255,0.7);
      border: 1px solid var(--line);
      border-radius: 14px;
      padding: 12px;
    }}
    .spotlight-kpi strong {{
      display: block;
      font-size: 1rem;
      margin-bottom: 4px;
    }}
    .spotlight-kpi span {{
      color: var(--muted);
      font-size: 0.85rem;
    }}
    .metric {{
      background: var(--panel-strong);
      border: 1px solid var(--line);
      border-radius: 18px;
      padding: 18px;
    }}
    .metric .label {{
      display: block;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.08em;
      font-size: 0.8rem;
    }}
    .metric .value {{
      display: block;
      margin-top: 10px;
      font-size: clamp(1.35rem, 2vw, 2.2rem);
      line-height: 1.05;
    }}
    .metric .hint {{
      display: block;
      margin-top: 8px;
      color: var(--muted);
      font-size: 0.92rem;
      line-height: 1.45;
    }}
    .panel-hint {{
      display: block;
      margin: 16px 0 0;
      color: var(--muted);
      font-size: 0.86rem;
      line-height: 1.5;
    }}
    .waste-flow-card {{
      margin-bottom: 18px;
    }}
    .waste-flow {{
      width: 100%;
      height: auto;
      display: block;
    }}
    .waste-flow-empty {{
      color: var(--muted);
      font-size: 0.95rem;
      padding: 8px 0 12px;
    }}
    .split {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 18px;
    }}
    .section-header {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 14px;
    }}
    .section-header h2, .section-header h3 {{
      margin: 0;
    }}
    .section-note {{
      margin: -4px 0 16px;
      color: var(--muted);
      font-size: 0.92rem;
      line-height: 1.45;
    }}
    .kpi-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
    }}
    .detail-toggle {{
      padding: 10px 14px;
      background: rgba(255,255,255,0.74);
      border: 1px solid var(--line);
      color: var(--ink);
      font-size: 0.92rem;
    }}
    .detail-section[hidden] {{
      display: none;
    }}
    .kpi {{
      border-top: 1px solid var(--line);
      padding-top: 12px;
    }}
    .kpi strong {{
      display: block;
      font-size: 1.06rem;
      margin-bottom: 4px;
    }}
    .kpi span {{
      color: var(--muted);
      font-size: 0.92rem;
    }}
    .kpi-hint {{
      display: block;
      margin-top: 4px;
      color: var(--muted);
      font-size: 0.78rem;
      line-height: 1.4;
    }}
    .cell-sub {{
      display: block;
      margin-top: 2px;
      color: var(--muted);
      font-size: 0.78rem;
    }}
    tr.is-idle td {{
      color: var(--warn);
    }}
    .chart-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 18px;
    }}
    .chart-card {{
      background: var(--panel-strong);
      border: 1px solid var(--line);
      border-radius: 18px;
      padding: 16px;
      transition: box-shadow 200ms ease, border-color 200ms ease;
    }}
    .chart-card:hover {{
      border-color: rgba(80, 93, 240, 0.34);
      box-shadow: 0 18px 38px rgba(72, 53, 36, 0.12);
    }}
    .chart-card.chart-wide {{
      grid-column: 1 / -1;
    }}
    .chart-card h3 {{
      margin: 0 0 10px;
      font-size: 1rem;
    }}
    .chart-svg {{
      width: 100%;
      height: auto;
      display: block;
      overflow: visible;
    }}
    .chart-empty {{
      color: var(--muted);
      font-size: 0.95rem;
      padding: 12px 0 6px;
    }}
    .gauge-row {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 12px;
      align-items: end;
    }}
    .gauge-svg {{
      width: 100%;
      max-width: 210px;
      height: auto;
      display: block;
      margin: 0 auto;
    }}
    /* Charts draw themselves in when a window becomes active, so switching
       tabs replays the reveal instead of every chart racing once at load.
       Everything animates from real geometry rather than a static image, and
       the reduced-motion rule above collapses each one to its final frame. */
    @keyframes chart-rise {{
      from {{ opacity: 0; transform: translateY(14px); }}
      to {{ opacity: 1; transform: translateY(0); }}
    }}
    @keyframes grow-x {{
      from {{ transform: scaleX(0); }}
      to {{ transform: scaleX(1); }}
    }}
    @keyframes grow-y {{
      from {{ transform: scaleY(0); }}
      to {{ transform: scaleY(1); }}
    }}
    @keyframes donut-draw {{
      from {{ stroke-dashoffset: var(--circ); }}
      to {{ stroke-dashoffset: var(--offset); }}
    }}
    @keyframes line-draw {{
      from {{ stroke-dashoffset: 1; }}
      to {{ stroke-dashoffset: 0; }}
    }}
    @keyframes soft-fade {{
      from {{ opacity: 0; }}
      to {{ opacity: 1; }}
    }}
    @keyframes cell-pop {{
      from {{ opacity: 0; transform: scale(0.55); }}
      to {{ opacity: 1; transform: scale(1); }}
    }}
    @keyframes panel-in {{
      from {{ opacity: 0; transform: translateY(10px); }}
      to {{ opacity: 1; transform: translateY(0); }}
    }}
    @keyframes value-pop {{
      from {{ opacity: 0; transform: translateY(6px) scale(0.96); }}
      to {{ opacity: 1; transform: translateY(0) scale(1); }}
    }}
    /* A window or view switch swaps content, so the new panels rise into place.
       Only the active window animates, and opacity/transform are compositor
       properties, which keeps this cheap even on a long dashboard. */
    .window.is-active .panel {{
      animation: panel-in 340ms cubic-bezier(0.2, 0.8, 0.2, 1) backwards;
    }}
    .window.is-active .metric .value {{
      animation: value-pop 420ms cubic-bezier(0.2, 0.8, 0.2, 1) 90ms backwards;
    }}
    button:active {{
      transform: translateY(1px) scale(0.99);
    }}
    .window.is-active .chart-card {{
      animation: chart-rise 460ms cubic-bezier(0.2, 0.8, 0.2, 1) backwards;
    }}
    .window.is-active .chart-card:nth-child(2) {{ animation-delay: 60ms; }}
    .window.is-active .chart-card:nth-child(3) {{ animation-delay: 120ms; }}
    .window.is-active .chart-card:nth-child(4) {{ animation-delay: 180ms; }}
    .chart-bar {{
      transform-box: fill-box;
      transform-origin: left center;
      animation: grow-x 640ms cubic-bezier(0.22, 0.9, 0.25, 1) backwards;
      animation-delay: calc(var(--i, 0) * 45ms);
    }}
    .chart-column {{
      transform-box: fill-box;
      transform-origin: center bottom;
      animation: grow-y 640ms cubic-bezier(0.22, 0.9, 0.25, 1) backwards;
      animation-delay: calc(var(--i, 0) * 60ms);
    }}
    .chart-line {{
      stroke-dasharray: 1;
      animation: line-draw 900ms ease-out 140ms backwards;
    }}
    .chart-area {{
      animation: soft-fade 900ms ease-out 120ms backwards;
      animation-delay: calc(var(--i, 0) * 90ms);
    }}
    .chart-dot {{
      transform-box: fill-box;
      transform-origin: center;
      animation: cell-pop 360ms ease-out backwards;
      animation-delay: calc(180ms + var(--i, 0) * 26ms);
      transition: r 150ms ease, fill-opacity 150ms ease;
    }}
    .chart-dot:hover {{
      r: 6.5;
      fill-opacity: 0.85;
    }}
    .chart-dot-last {{
      stroke: #fffaf2;
      stroke-width: 2.5;
    }}
    .donut-ring {{
      animation: donut-draw 950ms cubic-bezier(0.22, 0.9, 0.25, 1) backwards;
    }}
    .chart-cell {{
      transform-box: fill-box;
      transform-origin: center;
      animation: cell-pop 420ms ease-out backwards;
      animation-delay: calc(var(--i, 0) * 7ms);
    }}
    .gauge-value {{
      stroke-dasharray: 1;
      animation: line-draw 900ms ease-out 140ms backwards;
    }}
    .chart-tile {{
      transform-box: fill-box;
      transform-origin: center;
      animation: cell-pop 520ms cubic-bezier(0.22, 0.9, 0.25, 1) backwards;
      animation-delay: calc(var(--i, 0) * 40ms);
    }}
    .tool-share-bar span {{
      transform-origin: left center;
      animation: grow-x 700ms cubic-bezier(0.22, 0.9, 0.25, 1) backwards;
      animation-delay: calc(var(--i, 0) * 70ms);
    }}
    .empty-showcase {{
      background: linear-gradient(135deg, rgba(15,118,110,0.08), rgba(180,83,9,0.06));
      border: 1px solid var(--line);
      border-radius: 18px;
      padding: 18px;
      color: var(--ink);
    }}
    .empty-showcase strong {{
      display: block;
      margin-bottom: 6px;
      font-size: 1rem;
    }}
    .empty-showcase p {{
      margin: 0;
      color: var(--muted);
      line-height: 1.5;
    }}
    .rhythm-card {{
      padding: 18px;
      border-radius: 18px;
      background: linear-gradient(135deg, rgba(15,118,110,0.09), rgba(255,255,255,0.78));
      border: 1px solid var(--line);
    }}
    .rhythm-card h3 {{
      margin: 0 0 8px;
      font-size: 1rem;
    }}
    .rhythm-card p {{
      margin: 0;
      color: var(--muted);
      line-height: 1.55;
    }}
    .table-wrap {{
      overflow-x: auto;
    }}
    .project-drilldown {{
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 16px;
    }}
    .project-tab-list {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }}
    .project-tab-button {{
      padding: 10px 14px;
      background: rgba(255,255,255,0.72);
      color: var(--ink);
      border: 1px solid var(--line);
      font-weight: 700;
    }}
    .project-tab-button.is-active {{
      background: var(--accent);
      color: #fff;
      box-shadow: 0 12px 30px rgba(80, 93, 240, 0.18);
    }}
    .project-panel {{
      display: none;
      background: var(--panel-strong);
      border: 1px solid var(--line);
      border-radius: 20px;
      padding: 18px;
    }}
    .project-panel.is-active {{
      display: block;
    }}
    .project-meta {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 14px;
    }}
    .project-meta p {{
      margin: 8px 0 0;
      color: var(--muted);
      line-height: 1.5;
      max-width: 54ch;
    }}
    .project-actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
      justify-content: flex-end;
    }}
    .session-row {{
      cursor: pointer;
    }}
    .session-row:hover {{
      background: rgba(80, 93, 240, 0.06);
    }}
    .session-row td:first-child::after {{
      content: " +";
      opacity: 0.5;
      font-weight: 400;
    }}
    .session-row[aria-expanded="true"] td:first-child::after {{
      content: " -";
    }}
    .session-expansion td {{
      padding: 0;
      background: rgba(80, 93, 240, 0.04);
      border-top: none;
    }}
    .session-detail {{
      padding: 16px;
      display: grid;
      gap: 16px;
    }}
    .session-stats {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
      gap: 10px;
    }}
    .session-stat {{
      background: var(--panel-strong);
      border: 1px solid var(--line);
      border-radius: 12px;
      padding: 10px 12px;
    }}
    .session-stat strong {{
      display: block;
      font-size: 0.78rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      opacity: 0.65;
    }}
    .session-stat span {{
      display: block;
      margin-top: 4px;
      font-weight: 600;
      font-size: 0.9rem;
      word-break: break-word;
    }}
    .session-subsection table {{
      margin-top: 6px;
    }}
    .session-subsection h4 {{
      margin: 0 0 6px;
      font-size: 0.85rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      opacity: 0.7;
    }}
    .project-stats {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }}
    .project-stat {{
      border-top: 1px solid var(--line);
      padding-top: 12px;
    }}
    .project-stat strong {{
      display: block;
      font-size: 1.05rem;
      margin-bottom: 4px;
    }}
    .project-stat span {{
      color: var(--muted);
      font-size: 0.92rem;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.95rem;
    }}
    th, td {{
      text-align: left;
      padding: 12px 10px;
      border-bottom: 1px solid var(--line);
      vertical-align: top;
    }}
    th {{
      color: var(--muted);
      font-size: 0.78rem;
      text-transform: uppercase;
      letter-spacing: 0.08em;
    }}
    ul {{
      margin: 0;
      padding-left: 1.1rem;
    }}
    li {{
      margin: 0 0 10px;
      line-height: 1.5;
    }}
    .takeaway-list {{
      margin: 0;
      padding-left: 1.1rem;
    }}
    .takeaway-list li:last-child {{
      margin-bottom: 0;
    }}
    .tool-share {{
      display: flex;
      flex-direction: column;
      gap: 14px;
    }}
    .tool-share-row {{
      border-bottom: 1px solid var(--line);
      padding-bottom: 12px;
    }}
    .tool-share-row:last-child {{
      border-bottom: 0;
      padding-bottom: 0;
    }}
    .tool-share-head {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 10px;
      margin-bottom: 6px;
    }}
    .tool-share-head strong {{
      font-size: 1.02rem;
    }}
    .tool-share-head span {{
      color: var(--accent-2);
      font-weight: 700;
    }}
    .tool-share-bar {{
      height: 10px;
      border-radius: 999px;
      background: rgba(212, 106, 38, 0.12);
      overflow: hidden;
    }}
    .tool-share-bar span {{
      display: block;
      height: 100%;
      border-radius: 999px;
      background: linear-gradient(90deg, var(--accent-2), #d97706);
    }}
    .tool-share-meta {{
      margin-top: 6px;
      color: var(--muted);
      font-size: 0.86rem;
    }}
    .footer {{
      margin-top: 16px;
      color: var(--muted);
      font-size: 0.9rem;
      text-align: right;
    }}
    .print-note {{
      display: none;
      margin-top: 10px;
      color: var(--muted);
      font-size: 0.9rem;
    }}
    /* Every button on the page -- scope tabs, range tabs, export menu, project
       tabs, the detail disclosures -- is reachable by keyboard, so each one needs
       a visible ring. hover already lifts the mouse cursor's target; this is the
       keyboard's equivalent, and it is drawn with outline so it survives forced
       colors mode where a box-shadow would be dropped. */
    button:focus-visible,
    a:focus-visible,
    input:focus-visible,
    select:focus-visible,
    textarea:focus-visible,
    summary:focus-visible,
    [tabindex]:focus-visible {{
      outline: 3px solid var(--focus);
      outline-offset: 2px;
    }}
    .project-tab-button.is-active {{
      box-shadow: inset 0 0 0 2px rgba(255, 255, 255, 0.62),
        0 4px 12px rgba(80, 93, 240, 0.18);
    }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{
        animation-delay: 0ms !important;
        animation-duration: 0.01ms !important;
        animation-iteration-count: 1 !important;
        transition-duration: 0.01ms !important;
        scroll-behavior: auto !important;
      }}
      /* The hover lift is the only motion on the page. Left in place with a
         near-zero duration it reads as a jump rather than a transition, so it is
         removed rather than shortened. */
      button:hover, button:active {{
        transform: none;
      }}
    }}
    @media (max-width: 960px) {{
      .metric-grid, .split, .chart-grid, .kpi-grid, .project-stats, .spotlight-card, .spotlight-kpis {{ grid-template-columns: minmax(0, 1fr); }}
    }}
    @media (max-width: 600px) {{
      .panel {{ padding: 14px; }}
      .section-header, .project-tab-list {{ flex-wrap: wrap; }}
      .project-panel, .chart-card {{ padding: 10px; }}
      .chart-card {{ overflow-x: auto; }}
      .chart-card .chart-svg {{ min-width: 470px; }}
      .delta-badge, .action-button, .project-tab-button {{ white-space: normal; overflow-wrap: anywhere; }}
    }}
    @media print {{
      @page {{
        margin: 12mm;
      }}
      body {{
        background: #fff;
        -webkit-print-color-adjust: exact;
        print-color-adjust: exact;
      }}
      .page {{
        width: auto;
        padding: 0;
      }}
      .hero {{
        margin-bottom: 8mm;
      }}
      .hero, .panel {{
        box-shadow: none;
        backdrop-filter: none;
        break-inside: avoid;
        page-break-inside: avoid;
      }}
      .panel {{
        margin-bottom: 6mm;
      }}
      /* A printed report includes every panel, not just the view mode that was
         on screen when the reader hit Export. */
      body[data-view] [data-view] {{
        display: block !important;
      }}
      .chart-grid, .split, .kpi-grid {{
        grid-template-columns: 1fr !important;
      }}
      .chart-card.chart-wide {{
        grid-column: auto;
      }}
      /* A printed page is a still frame, not a recording. */
      .window.is-active .panel, .window.is-active .metric .value,
      .window.is-active .chart-card, .chart-bar, .chart-column, .chart-line,
      .chart-area, .chart-dot, .donut-ring, .chart-cell, .gauge-value,
      .chart-tile, .tool-share-bar span {{
        animation: none !important;
      }}
      .table-wrap {{
        overflow: visible;
      }}
      .detail-section[hidden] {{
        display: block !important;
      }}
      .detail-toggle {{
        display: none;
      }}
      .print-note {{
        display: block;
      }}
      .window {{
        display: none !important;
      }}
      .canvas-surface {{
        display: none !important;
      }}
      .window.is-active {{
        display: block !important;
      }}
      dialog {{
        display: none !important;
      }}
    }}
    .leaderboard-dialog {{
      width: min(460px, calc(100vw - 32px));
      padding: 0;
      border: 1px solid var(--line);
      border-radius: 24px;
      background: var(--panel-strong);
      color: var(--ink);
      box-shadow: 0 30px 80px rgba(75, 56, 40, 0.28);
    }}
    .leaderboard-dialog::backdrop {{
      background: rgba(31, 26, 23, 0.42);
    }}
    .policy-dialog {{
      width: min(760px, calc(100vw - 24px));
      max-height: min(88vh, 900px);
      padding: 0;
      border: 1px solid var(--line);
      border-radius: 24px;
      background: var(--panel-strong);
      color: var(--ink);
      box-shadow: 0 30px 80px rgba(75, 56, 40, 0.28);
    }}
    .policy-dialog::backdrop {{
      background: rgba(31, 26, 23, 0.42);
    }}
    .policy-dialog-shell {{
      display: flex;
      flex-direction: column;
      gap: 14px;
      padding: 24px 26px 22px;
      max-height: min(88vh, 900px);
    }}
    .policy-dialog-head {{
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 16px;
    }}
    .policy-dialog-head h2 {{
      margin: 0;
      font-size: 22px;
    }}
    .policy-eyebrow {{
      margin: 0 0 4px;
      font-size: 11px;
      letter-spacing: 0.12em;
      text-transform: uppercase;
      color: var(--muted);
      font-weight: 700;
    }}
    .policy-filename {{
      margin: 5px 0 0;
      color: var(--muted);
      font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
      font-size: 13px;
      word-break: break-all;
    }}
    .policy-markdown {{
      margin: 0;
      padding: 16px 18px;
      overflow: auto;
      border: 1px solid var(--line);
      border-radius: 16px;
      background: #1f1a17;
      color: #fffaf2;
      font-family: "SFMono-Regular", Consolas, "Liberation Mono", monospace;
      font-size: 12.5px;
      line-height: 1.6;
      white-space: pre-wrap;
      word-break: break-word;
    }}
    .policy-actions {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
    }}
    .policy-feedback {{
      margin-right: auto;
      color: var(--muted);
      font-size: 13px;
    }}
    .leaderboard-form {{
      display: flex;
      flex-direction: column;
      gap: 10px;
      padding: 26px 28px 22px;
    }}
    .leaderboard-form h2 {{
      margin: 0;
      font-size: 22px;
    }}
    .leaderboard-note {{
      margin: 0 0 4px;
      color: var(--muted);
      font-size: 14px;
      line-height: 1.5;
    }}
    .leaderboard-label {{
      font-size: 12px;
      letter-spacing: 0.1em;
      text-transform: uppercase;
      color: var(--muted);
      font-weight: 700;
    }}
    .leaderboard-input {{
      width: 100%;
      padding: 12px 14px;
      border: 1px solid var(--line);
      border-radius: 14px;
      background: #fff;
      color: var(--ink);
      font: inherit;
    }}
    .leaderboard-input:focus {{
      outline: 2px solid var(--accent);
      outline-offset: 1px;
    }}
    .leaderboard-preview {{
      margin: 0;
      padding: 12px 14px;
      border-radius: 14px;
      background: rgba(80, 93, 240, 0.08);
      color: var(--ink);
      font-size: 14px;
      line-height: 1.5;
    }}
    .leaderboard-error {{
      margin: 0;
      color: #9f1239;
      font-size: 14px;
    }}
    .leaderboard-status {{
      margin: 0;
      color: var(--accent);
      font-size: 14px;
      font-weight: 700;
    }}
    .leaderboard-actions {{
      display: flex;
      gap: 10px;
      justify-content: flex-end;
      margin-top: 6px;
    }}
{wrapped_css}
{css}
{canvas_css}

    .canvas-surface {{ display: none; }}
    body[data-view="canvas"] {{ display: flex; flex-direction: column; height: 100dvh; overflow: hidden; }}
    body[data-view="canvas"] .page {{
      display: flex;
      flex: 1 1 auto;
      flex-direction: column;
      width: 100%;
      max-width: none;
      min-height: 0;
      margin: 0;
      padding: 0;
    }}
    body[data-view="canvas"] .canvas-surface {{ display: block; flex: 1 1 auto; min-height: 0; }}
    body[data-view="canvas"] .canvas-mount,
    body[data-view="canvas"] .canvas-shell {{ height: 100%; min-height: 0; }}
    body[data-view="canvas"] .canvas-shell {{ border: 0; border-radius: 0; }}
    body[data-view="canvas"] .window,
    body[data-view="canvas"] .personal-section,
    body[data-view="canvas"] .hero,
    body[data-view="canvas"] .footer {{ display: none !important; }}
    body[data-view="canvas"] [data-export-menu],
    body[data-view="canvas"] [data-action="copy-summary"],
    body[data-view="canvas"] [data-action="toggle-export"] {{ display: none !important; }}
  </style>
</head>
<body data-default-scope="{escape(default_scope_key)}" data-default-window="{escape(default_window_key)}" data-default-view="summary" data-view="summary">
  <header class="mast">
    <div class="mast-inner">
      <div class="wordmark"><span aria-hidden="true"></span>codex-stats</div>
            <div class="view-tabs" role="group" aria-label="View mode">
              <button class="view-button is-active" type="button" data-view-button="summary" aria-pressed="true" aria-keyshortcuts="H">{icon("Summary")}Overview</button>
              <button class="view-button" type="button" data-view-button="canvas" aria-pressed="false" aria-keyshortcuts="C">{icon("Canvas")}Canvas</button>
              <button class="view-button" type="button" data-view-button="visual" aria-pressed="false" aria-keyshortcuts="G">{icon("Graphs")}Analytics</button>
              <button class="view-button" type="button" data-view-button="stats" aria-pressed="false" aria-keyshortcuts="S">{icon("Stats")}Explorer</button>
            </div>
        <div class="actions">
          <div class="action-group">
            <button class="action-button" type="button" aria-label="Dark mode" title="Toggle dark mode" data-theme-switch>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z"/></svg>
            </button>
            <button class="action-button" type="button" data-settings>Settings</button>
            <div class="export-wrap">
              <button class="action-button" type="button" data-action="toggle-export">{icon("Export")}Share</button>
              <div class="export-menu" data-export-menu>
                {wrapped_button}
                {leaderboard_button}
                <button class="export-item" type="button" data-action="copy-summary"><strong>Copy Summary</strong></button>
                <button class="export-item" type="button" data-share-card><strong>PNG card or README badge</strong></button>
                <button class="export-item" type="button" data-action="pdf">
                  <strong>Download PDF</strong>
                  <span>Best for printing or sending the active view as a full report.</span>
                </button>
                <button class="export-item" type="button" data-jpg="page-card">
                  <strong>Full Page JPG</strong>
                  <span>Best for downloading the active dashboard page as one tall image.</span>
                </button>
                <button class="export-item" type="button" data-jpg="summary-card">
                  <strong>Summary JPG</strong>
                  <span>Best for a quick share card with headline metrics.</span>
                </button>
                <button class="export-item" type="button" data-jpg="cost-card">
                  <strong>Cost JPG</strong>
                  <span>Best for cost reviews and spend snapshots.</span>
                </button>
                <button class="export-item" type="button" data-jpg="focus-card">
                  <strong>Focus JPG</strong>
                  <span>Best for showing anomalies and next steps.</span>
                </button>
                <button class="export-item" type="button" data-jpg="projects-card">
                  <strong>Projects JPG</strong>
                  <span>Best for README embeds and project-share summaries.</span>
                </button>
                <button class="export-item" type="button" data-jpg="heatmap-card">
                  <strong>Heatmap JPG</strong>
                  <span>Best for showing when work happens across the week.</span>
                </button>
              </div>
            </div>
          </div>
          <span class="copy-feedback" role="status" data-copy-feedback></span>
        </div>
    </div>
  </header>
  <main class="page">
    <section class="hero">
      {coverage_note_html}
      <div class="toolbar">
        <div><h1>Coding agent usage</h1><p class="stamp">Generated {escape(generated_at)} <button type="button" id="refresh-report" hidden>Refresh</button></p></div>
        <select data-source aria-label="Source">{scope_options}</select>
        <div class="range-tabs" role="group" aria-label="Time window">{range_buttons}</div>
      </div>
      <button class="tab-button" type="button" data-insights>{icon("Bars")} Compare agents and models · All agents</button>
      {demo_note}
      {config_error_html}
      {budget_html}
      {regression_html}
      {leaks_banner_html}
      {telemetry_html}
          <label class="search-field">
            <span class="search-icon" aria-hidden="true">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"></circle><path d="m20 20-3.5-3.5"></path></svg>
            </span>
            <input class="search-input" type="search" data-dashboard-search placeholder="Filter sessions, projects, models, requests" aria-label="Filter dashboard rows">
          </label>
      <details class="advanced" id="request-index" hidden>
        <summary>Individual requests</summary>
        <p>Recorded request times for sessions started in this range · local time · no prompt text</p>
        <div class="table-wrap"><table><thead><tr><th>Request</th><th>Time</th><th>Project</th>
          <th>Agent</th><th>Model</th><th>Session</th></tr></thead><tbody></tbody></table></div>
        <button class="tab-button" type="button">Show more</button>
      </details>
      {recent_commits_html}
      <p class="print-note" data-print-note>PDF export prints the active tab as a report.</p>
    </section>
    {scope_sections}
    <section class="canvas-surface" aria-label="Agent Canvas">
      <div class="canvas-mount" data-canvas-mount></div>
    </section>
    {personal_sections}

    <div class="footer">Generated by codex-stats</div>
  </main>
  <dialog id="settings" aria-label="Settings">
    <form method="dialog"><button class="tab-button">Close</button></form>
    <h2>Settings</h2>
    <label>Overview layout <select id="arrange"><option value="standard">Standard</option><option value="chart">Metrics and chart</option><option value="numbers">Metrics only</option></select></label>
    {source_health_html}
  </dialog>
  {policy_dialog}
  {leaderboard_dialog}
  {wrapped_dialog}
  <script>
    const dashboardAssets = {assets_json};
    const dashboardSummaries = {summaries_json};
    const telemetryJson = {telemetry_json};
    const telemetryMarkdown = {telemetry_markdown};
    const source = document.querySelector("[data-source]");
    const rangeButtons = Array.from(document.querySelectorAll("[data-window-button]"));
    const viewButtons = Array.from(document.querySelectorAll("[data-view-button]"));
    const windows = Array.from(document.querySelectorAll(".window"));
    const exportWrap = document.querySelector(".export-wrap");
    const exportMenu = document.querySelector("[data-export-menu]");
    document.querySelector("[data-settings]").onclick = () => document.querySelector("#settings").showModal();
    exportMenu.addEventListener("click", event => {{
      if (event.target.closest("button")) exportMenu.classList.remove("is-open");
    }});
    document.addEventListener("keydown", event => {{
      if (event.key === "Escape" && exportMenu.classList.contains("is-open")) {{
        exportMenu.classList.remove("is-open");
        document.querySelector('[data-action="toggle-export"]').focus();
      }}
    }});
    const printNote = document.querySelector("[data-print-note]");
    const copyFeedback = document.querySelector("[data-copy-feedback]");
    const searchInput = document.querySelector("[data-dashboard-search]");
    let activeScope = document.body.dataset.defaultScope || source.value || "";
    let activeWindow = document.body.dataset.defaultWindow || rangeButtons[0]?.dataset.windowButton || "";
    let activeView = document.body.dataset.defaultView || "summary";
    let expandedForPrint = [];
    let pendingPrintTitle = null;
    let activeProjectPolicy = null;

    function activeSectionId() {{
      return activeScope + "-" + activeWindow;
    }}

    function activeSection() {{
      return windows.find((section) => section.dataset.scope === activeScope && section.dataset.window === activeWindow);
    }}

    function setFeedback(message) {{
      if (copyFeedback) {{
        copyFeedback.textContent = message;
      }}
    }}

    function exportTimestamp() {{
      const now = new Date();
      const yyyy = now.getFullYear();
      const mm = String(now.getMonth() + 1).padStart(2, "0");
      const dd = String(now.getDate()).padStart(2, "0");
      const hh = String(now.getHours()).padStart(2, "0");
      const min = String(now.getMinutes()).padStart(2, "0");
      const sec = String(now.getSeconds()).padStart(2, "0");
      return `${{yyyy}}${{mm}}${{dd}}-${{hh}}${{min}}${{sec}}`;
    }}

    function triggerJpgDownloadFromCanvas(canvas, filename) {{
      const link = document.createElement("a");
      link.download = filename;
      return new Promise((resolve) => {{
        canvas.toBlob((jpgBlob) => {{
          if (jpgBlob) {{
            const jpgObjectUrl = URL.createObjectURL(jpgBlob);
            try {{
              link.href = jpgObjectUrl;
              document.body.appendChild(link);
              link.click();
              link.remove();
            }} finally {{
              URL.revokeObjectURL(jpgObjectUrl);
            }}
            resolve(true);
            return;
          }}
          // Fallback for browsers that cannot provide a JPG blob.
          link.href = canvas.toDataURL("image/jpeg", 0.94);
          document.body.appendChild(link);
          link.click();
          link.remove();
          resolve(true);
        }}, "image/jpeg", 0.94);
      }});
    }}

    async function downloadRenderedPageJpg() {{
      const page = document.querySelector(".page");
      const hero = document.querySelector(".hero");
      const activeSectionEl = activeSection();
      const footer = document.querySelector(".footer");
      if (!page || !hero || !activeSectionEl || !footer) {{
        throw new Error("Missing page sections");
      }}

      const sandbox = document.createElement("div");
      sandbox.style.position = "fixed";
      sandbox.style.left = "-99999px";
      sandbox.style.top = "0";
      sandbox.style.width = `${{Math.ceil(page.getBoundingClientRect().width)}}px`;
      sandbox.style.background = "#f5f7fc";
      sandbox.style.zIndex = "-1";

      const clonePage = document.createElement("main");
      clonePage.className = "page";
      clonePage.appendChild(hero.cloneNode(true));
      clonePage.appendChild(activeSectionEl.cloneNode(true));
      clonePage.appendChild(footer.cloneNode(true));
      clonePage.querySelectorAll(".detail-section").forEach((section) => {{
        section.hidden = false;
      }});
      clonePage.querySelectorAll(".detail-toggle").forEach((toggle) => {{
        toggle.remove();
      }});
      clonePage.querySelectorAll(".range-tabs, [data-source], .print-note, .search-field").forEach((node) => {{
        node.remove();
      }});
      sandbox.appendChild(clonePage);
      document.body.appendChild(sandbox);

      const width = Math.max(1200, Math.ceil(clonePage.getBoundingClientRect().width));
      const height = Math.max(1600, Math.ceil(clonePage.scrollHeight + 24));
      const styleText = Array.from(document.querySelectorAll("style"))
        .map((style) => style.textContent || "")
        .join("\\n");
      const serialized = new XMLSerializer().serializeToString(clonePage);
      const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${{width}}" height="${{height}}" viewBox="0 0 ${{width}} ${{height}}"><foreignObject width="100%" height="100%"><body xmlns="http://www.w3.org/1999/xhtml" data-view="${{activeView}}"><style>${{styleText}}</style>${{serialized}}</body></foreignObject></svg>`;
      const blob = new Blob([svg], {{ type: "image/svg+xml;charset=utf-8" }});
      const url = URL.createObjectURL(blob);
      try {{
        const image = new Image();
        const loaded = new Promise((resolve, reject) => {{
          image.onload = resolve;
          image.onerror = reject;
        }});
        image.src = url;
        await loaded;
        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        const context = canvas.getContext("2d");
        if (!context) {{
          throw new Error("Canvas context unavailable");
        }}
        context.fillStyle = "#fffaf2";
        context.fillRect(0, 0, width, height);
        context.drawImage(image, 0, 0, width, height);
        await triggerJpgDownloadFromCanvas(canvas, `agent-stats-${{activeScope}}-${{activeWindow}}-full-page-${{exportTimestamp()}}.jpg`);
      }} finally {{
        URL.revokeObjectURL(url);
        sandbox.remove();
      }}
    }}

    function reflectActive() {{
      source.value = activeScope;
      showInsights();
      rangeButtons.forEach((button) => {{
        button.classList.toggle("is-active", button.dataset.windowButton === activeWindow);
        button.setAttribute("aria-pressed", button.dataset.windowButton === activeWindow);
      }});
      windows.forEach((section) => {{
        section.classList.toggle(
          "is-active",
          section.dataset.scope === activeScope && section.dataset.window === activeWindow
        );
      }});
      const scopeLabel = source.selectedOptions[0]?.textContent || "Overview";
      const rangeLabel = rangeButtons.find((button) => button.dataset.windowButton === activeWindow)?.textContent || "Stats";
      document.title = `{page_title} - ${{scopeLabel}} / ${{rangeLabel}}`;
      const active = activeSection();
      const heading = active?.querySelector(".window-title h2")?.textContent || "Range";
      const generatedAt = {_json_for_script(generated_at)};
      if (printNote) {{
        printNote.textContent = `PDF export will print ${{heading}} with expanded details. Generated ${{generatedAt}}.`;
      }}
      exportMenu?.classList.remove("is-open");
      setFeedback("");
      applySearch();
    }}

    function applySearch() {{
      const query = activeView === "stats" ? (searchInput?.value || "").trim().toLowerCase() : "";
      const active = activeSection();
      if (!active) return;
      updateRequests(query);
      active.querySelectorAll("tbody tr:not(.session-expansion), .project-card, .history-row, .session-row").forEach((row) => {{
        const text = row.textContent + " " + (row.dataset.sessionId || "");
        row.hidden = Boolean(query) && !text.toLowerCase().includes(query);
        if (row.matches(".session-row") && row.nextElementSibling?.matches(".session-expansion")) {{
          row.nextElementSibling.hidden = row.hidden || row.getAttribute("aria-expanded") !== "true";
        }}
      }});
    }}

    function setActiveScope(key) {{
      activeScope = key;
      reflectActive();
    }}

    function setActiveWindow(key) {{
      activeWindow = key;
      reflectActive();
    }}

    function setActiveView(view) {{
      activeView = view;
      document.body.dataset.view = view;
      applySearch();
      window.__codexStatsEnsureCanvas?.(view === "canvas");
      showInsights();
      viewButtons.forEach((button) => {{
        const active = button.dataset.viewButton === view;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-pressed", String(active));
      }});
      setFeedback("");
    }}

    function beforePrint() {{
      const active = activeSection();
      expandedForPrint = [];
      active?.querySelectorAll(".detail-section").forEach((section) => {{
        const toggleId = section.id;
        const toggle = active.querySelector(`[data-toggle-details="${{toggleId}}"]`);
        expandedForPrint.push({{
          id: toggleId,
          hidden: section.hidden,
          expanded: toggle?.getAttribute("aria-expanded") || "false",
          label: toggle?.textContent || "Show details",
        }});
        section.hidden = false;
        if (toggle) {{
          toggle.setAttribute("aria-expanded", "true");
          toggle.textContent = "Hide details";
        }}
      }});
    }}

    function afterPrint() {{
      const active = activeSection();
      expandedForPrint.forEach((item) => {{
        const section = active?.querySelector(`#${{item.id}}`);
        const toggle = active?.querySelector(`[data-toggle-details="${{item.id}}"]`);
        if (section) {{
          section.hidden = item.hidden;
        }}
        if (toggle) {{
          toggle.setAttribute("aria-expanded", item.expanded);
          toggle.textContent = item.label;
        }}
      }});
      expandedForPrint = [];
    }}

    async function inflateAsset(raw) {{
      // Export cards are embedded gzip-then-base64 to keep the page lean; only the
      // card being downloaded is inflated, so the other ninety-odd stay cold.
      if (!raw.includes("/")) {{
        return raw;
      }}
      const bytes = Uint8Array.from(atob(raw), (ch) => ch.charCodeAt(0));
      try {{
        // DecompressionStream(gzip) handles the whole gzip framing, so no
        // manual inflate is needed here.
        const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
        return await new Response(stream).text();
      }} catch (error) {{
        // DecompressionStream is missing (legacy engines); fall back to trying the
        // raw payload so the export path still hands the browser *something*.
        return `<!-- gzip payload not readable in this browser -->${{raw}}`;
      }}
    }}

    async function downloadJpg(assetKey, options = {{}}) {{
      const forceSvgAsset = options.forceSvgAsset === true;
      if (assetKey === "page-card" && !forceSvgAsset) {{
        try {{
          await downloadRenderedPageJpg();
          setFeedback("JPG downloaded.");
        }} catch (error) {{
          setFeedback("Full-page capture failed, downloaded full-page card instead.");
          await downloadJpg("page-card", {{ forceSvgAsset: true }});
        }}
        return;
      }}
      const raw = dashboardAssets[activeSectionId()]?.[assetKey];
      if (!raw) {{
        setFeedback("No JPG export available for this view.");
        return;
      }}
      const content = await inflateAsset(raw);
      const blob = new Blob([content], {{ type: "image/svg+xml;charset=utf-8" }});
      const url = URL.createObjectURL(blob);
      try {{
        const image = new Image();
        const loaded = new Promise((resolve, reject) => {{
          image.onload = resolve;
          image.onerror = reject;
        }});
        image.src = url;
        await loaded;

        const canvas = document.createElement("canvas");
        const width = image.naturalWidth || 1200;
        const height = image.naturalHeight || 630;
        canvas.width = width;
        canvas.height = height;
        const context = canvas.getContext("2d");
        if (!context) {{
          return;
        }}
        context.fillStyle = "#fffaf2";
        context.fillRect(0, 0, width, height);
        context.drawImage(image, 0, 0, width, height);

        await triggerJpgDownloadFromCanvas(canvas, `agent-stats-${{activeScope}}-${{activeWindow}}-${{assetKey}}-${{exportTimestamp()}}.jpg`);
        setFeedback("JPG downloaded.");
      }} catch (error) {{
        setFeedback("JPG export failed. Please try again.");
      }} finally {{
        URL.revokeObjectURL(url);
      }}
    }}

    function downloadTelemetryReport(format) {{
      const content = format === "json" ? telemetryJson : telemetryMarkdown;
      if (!content) {{
        setFeedback("No telemetry report is available for this page.");
        return;
      }}
      const blob = new Blob([content], {{ type: format === "json" ? "application/json;charset=utf-8" : "text/markdown;charset=utf-8" }});
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `codex-stats-telemetry-${{exportTimestamp()}}.${{format === "json" ? "json" : "md"}}`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setFeedback("Telemetry report downloaded. Nothing was uploaded.");
    }}

    function openProjectPolicy(button) {{
      const panel = button.closest("[data-project-panel]");
      const payloadElement = panel?.querySelector("[data-policy-json]");
      const dialog = document.querySelector("[data-policy-dialog]");
      if (!payloadElement || !dialog) {{
        setFeedback("No policy is available for this project yet.");
        return;
      }}
      let payload = null;
      try {{
        payload = JSON.parse(payloadElement.textContent || "{{}}");
      }} catch (error) {{
        setFeedback("The project policy could not be read.");
        return;
      }}
      if (!payload?.content || !payload?.filename) {{
        setFeedback("No policy is available for this project yet.");
        return;
      }}
      activeProjectPolicy = payload;
      const title = dialog.querySelector("[data-policy-title]");
      const filename = dialog.querySelector("[data-policy-filename]");
      const markdown = dialog.querySelector("[data-policy-markdown]");
      const feedback = dialog.querySelector("[data-policy-feedback]");
      if (title) title.textContent = `Policy for ${{payload.project || "this project"}}`;
      if (filename) filename.textContent = payload.filename;
      if (markdown) markdown.textContent = payload.content;
      if (feedback) feedback.textContent = "Existing AGENTS.md/CLAUDE.md is never changed.";
      if (typeof dialog.showModal === "function") {{
        dialog.showModal();
      }} else {{
        dialog.setAttribute("open", "");
      }}
    }}

    async function copyTextWithFallback(text) {{
      if (navigator.clipboard?.writeText) {{
        try {{
          await navigator.clipboard.writeText(text);
          return true;
        }} catch (error) {{
        }}
      }}
      const textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.setAttribute("readonly", "readonly");
      textarea.style.position = "absolute";
      textarea.style.left = "-9999px";
      document.body.appendChild(textarea);
      textarea.select();
      const copied = document.execCommand("copy");
      textarea.remove();
      return copied;
    }}

    async function copyProjectPolicy() {{
      const feedback = document.querySelector("[data-policy-feedback]");
      if (!activeProjectPolicy?.content) {{
        if (feedback) feedback.textContent = "No policy is available for this project yet.";
        return;
      }}
      try {{
        const copied = await copyTextWithFallback(activeProjectPolicy.content);
        if (feedback) {{
          feedback.textContent = copied
            ? "Policy copied to clipboard. Existing instructions were not changed."
            : "Copy failed. Select the markdown and copy it manually.";
        }}
      }} catch (error) {{
        if (feedback) feedback.textContent = "Copy failed. Select the markdown and copy it manually.";
      }}
    }}

    function downloadProjectPolicy() {{
      const feedback = document.querySelector("[data-policy-feedback]");
      if (!activeProjectPolicy?.content || !activeProjectPolicy?.filename) {{
        if (feedback) feedback.textContent = "No policy is available for this project yet.";
        return;
      }}
      const blob = new Blob([activeProjectPolicy.content], {{ type: "text/markdown;charset=utf-8" }});
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = activeProjectPolicy.filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      if (feedback) feedback.textContent = `Downloaded ${{activeProjectPolicy.filename}}. Existing instructions were not changed.`;
    }}

    async function copySummary() {{
      const content = dashboardSummaries[activeSectionId()];
      if (!content) {{
        setFeedback("No summary available.");
        return;
      }}
      try {{
        if (navigator.clipboard?.writeText) {{
          await navigator.clipboard.writeText(content);
        }} else {{
          const textarea = document.createElement("textarea");
          textarea.value = content;
          textarea.setAttribute("readonly", "readonly");
          textarea.style.position = "absolute";
          textarea.style.left = "-9999px";
          document.body.appendChild(textarea);
          textarea.select();
          document.execCommand("copy");
          textarea.remove();
        }}
        setFeedback("Summary copied.");
      }} catch (error) {{
        setFeedback("Copy failed.");
      }}
    }}

    source.addEventListener("change", () => setActiveScope(source.value));
    rangeButtons.forEach((button) => {{
      button.addEventListener("click", () => setActiveWindow(button.dataset.windowButton));
    }});
    viewButtons.forEach((button) => {{
      button.addEventListener("click", () => setActiveView(button.dataset.viewButton));
    }});
    document.addEventListener("keydown", (event) => {{
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target;
      const tag = target && target.tagName ? target.tagName.toLowerCase() : "";
      if (tag === "input" || tag === "textarea" || tag === "select" || target?.isContentEditable) return;
      const key = event.key.toLowerCase();
      if (document.querySelector("dialog[open]")) return;
      if (key === "h") setActiveView("summary");
      if (key === "g") setActiveView("visual");
      if (key === "s") setActiveView("stats");
      if (key === "c") setActiveView("canvas");
    }});
    searchInput?.addEventListener("input", applySearch);
    document.querySelector('[data-action="toggle-export"]')?.addEventListener("click", () => {{
      exportMenu?.classList.toggle("is-open");
    }});
    document.querySelectorAll("[data-commit-toggle]").forEach((button) => {{
      button.addEventListener("click", () => {{
        const item = button.closest("[data-commit-item]");
        const panel = item?.querySelector("[data-commit-sessions]");
        if (!panel) return;
        const expanded = button.getAttribute("aria-expanded") === "true";
        button.setAttribute("aria-expanded", String(!expanded));
        panel.hidden = expanded;
        const label = button.querySelector("[data-commit-expand-label]");
        if (label) label.textContent = expanded ? "Show sessions" : "Hide sessions";
      }});
    }});
    document.querySelector('[data-action="copy-summary"]')?.addEventListener("click", copySummary);
    document.querySelector('[data-action="download-telemetry-json"]')?.addEventListener("click", () => downloadTelemetryReport("json"));
    document.querySelector('[data-action="download-telemetry-md"]')?.addEventListener("click", () => downloadTelemetryReport("markdown"));
    document.querySelectorAll("[data-policy-button]").forEach((button) => {{
      button.addEventListener("click", () => openProjectPolicy(button));
    }});
    const policyDialog = document.querySelector("[data-policy-dialog]");
    if (policyDialog) {{
      policyDialog.querySelector("[data-policy-close]")?.addEventListener("click", () => policyDialog.close());
      policyDialog.querySelector("[data-policy-copy]")?.addEventListener("click", copyProjectPolicy);
      policyDialog.querySelector("[data-policy-download]")?.addEventListener("click", downloadProjectPolicy);
      policyDialog.addEventListener("click", (event) => {{
        if (event.target === policyDialog) policyDialog.close();
      }});
    }}
    document.querySelector('[data-action="pdf"]')?.addEventListener("click", () => {{
      exportMenu?.classList.remove("is-open");
      beforePrint();
      const previousTitle = document.title;
      document.title = `agent-stats-${{activeScope}}-${{activeWindow}}-report-${{exportTimestamp()}}`;
      pendingPrintTitle = previousTitle;
      window.print();
    }});
    window.addEventListener("beforeprint", beforePrint);
    window.addEventListener("afterprint", () => {{
      afterPrint();
      if (pendingPrintTitle !== null) {{
        document.title = pendingPrintTitle;
        pendingPrintTitle = null;
      }}
    }});
    document.querySelectorAll("[data-jpg]").forEach((button) => {{
      button.addEventListener("click", async () => {{
        exportMenu?.classList.remove("is-open");
        await downloadJpg(button.dataset.jpg);
      }});
    }});
    document.querySelectorAll("[data-toggle-details]").forEach((button) => {{
      button.addEventListener("click", () => {{
        const target = document.getElementById(button.dataset.toggleDetails);
        const expanded = button.getAttribute("aria-expanded") === "true";
        button.setAttribute("aria-expanded", expanded ? "false" : "true");
        button.textContent = expanded ? "Show details" : "Hide details";
        if (target) {{
          target.hidden = expanded;
        }}
      }});
    }});
    document.querySelectorAll(".project-drilldown").forEach((drilldown) => {{
      const buttons = Array.from(drilldown.querySelectorAll("[data-project-target]"));
      const panels = Array.from(drilldown.querySelectorAll("[data-project-panel]"));
      function setActiveProject(projectId) {{
        buttons.forEach((button) => {{
          button.classList.toggle("is-active", button.dataset.projectTarget === projectId);
        }});
        panels.forEach((panel) => {{
          panel.classList.toggle("is-active", panel.dataset.projectPanel === projectId);
        }});
      }}
      buttons.forEach((button) => {{
        button.addEventListener("click", () => setActiveProject(button.dataset.projectTarget));
      }});
      if (buttons.length) {{
        setActiveProject(buttons[0].dataset.projectTarget);
      }}
    }});
    document.querySelectorAll(".session-row").forEach((row) => {{
      row.addEventListener("click", () => {{
        const session = row.dataset.sessionId;
        const expansion = Array.from(
          row.parentElement?.querySelectorAll("[data-session-expansion]") ?? []
        ).find((item) => item.dataset.sessionExpansion === session);
        if (!expansion) {{
          return;
        }}
        const open = !expansion.hidden;
        expansion.hidden = open;
        row.setAttribute("aria-expanded", String(!open));
      }});
    }});
    document.addEventListener("click", (event) => {{
      if (exportWrap && !exportWrap.contains(event.target)) {{
        exportMenu?.classList.remove("is-open");
      }}
    }});
    const leaderboardConfig = {leaderboard_json};
    const leaderboardDialog = document.querySelector("[data-leaderboard-dialog]");
    if (leaderboardConfig && leaderboardDialog) {{
      const leaderboardInput = leaderboardDialog.querySelector("[data-leaderboard-username]");
      const leaderboardError = leaderboardDialog.querySelector("[data-leaderboard-error]");
      const leaderboardStatus = leaderboardDialog.querySelector("[data-leaderboard-status]");
      const leaderboardPreview = leaderboardDialog.querySelector("[data-leaderboard-preview]");
      const leaderboardConfirm = leaderboardDialog.querySelector("[data-leaderboard-confirm]");
      const leaderboardFormatter = new Intl.NumberFormat("en-US");

      function formatLeaderboardCount(value) {{
        const count = Number(value) || 0;
        if (count >= 1000000000) {{
          return `${{(count / 1000000000).toFixed(2)}}B`;
        }}
        if (count >= 1000000) {{
          return `${{(count / 1000000).toFixed(2)}}M`;
        }}
        if (count >= 1000) {{
          return `${{(count / 1000).toFixed(1)}}K`;
        }}
        return leaderboardFormatter.format(count);
      }}

      function setLeaderboardMessage(node, message) {{
        node.textContent = message;
        node.hidden = !message;
      }}

      function renderLeaderboardPreview() {{
        const parts = (leaderboardConfig.clis ?? []).map(
          (item) => `${{item.label}} ${{formatLeaderboardCount(item.tokens)}}`
        );
        leaderboardPreview.textContent = parts.length
          ? `Sending ${{formatLeaderboardCount(leaderboardConfig.totalTokens)}} tokens across ${{parts.join(", ")}} · $${{(leaderboardConfig.costMicros / 1_000_000).toFixed(2)}} estimated cost`
          : "No CLI usage has been recorded on this machine yet.";
      }}

      async function submitToLeaderboard() {{
        const username = leaderboardInput.value.trim();
        if (!/^[A-Za-z0-9_-]{{1,20}}$/.test(username)) {{
          setLeaderboardMessage(leaderboardError, "Use 1-20 characters: letters, numbers, _ or -.");
          return;
        }}
        setLeaderboardMessage(leaderboardError, "");
        setLeaderboardMessage(leaderboardStatus, "");
        leaderboardConfirm.disabled = true;
        leaderboardConfirm.textContent = "Submitting…";
        try {{
          // Only the username is sent. Totals are read from local data by codex-stats.
          // text/plain keeps this a CORS-simple request, so there is no preflight.
          const response = await fetch(leaderboardConfig.submitUrl, {{
            method: "POST",
            headers: {{ "Content-Type": "text/plain" }},
            body: JSON.stringify({{ username }}),
          }});
          const payload = await response.json();
          if (!response.ok || !payload.ok) {{
            throw new Error(payload.error || `Request failed with ${{response.status}}`);
          }}
          setLeaderboardMessage(
            leaderboardStatus,
            `${{payload.updated}} You are #${{payload.rank}} with ${{formatLeaderboardCount(payload.totalTokens)}} tokens.`
          );
          leaderboardInput.disabled = true;
          leaderboardConfirm.textContent = "Submitted";
        }} catch (error) {{
          setLeaderboardMessage(leaderboardError, error.message);
          leaderboardConfirm.disabled = false;
          leaderboardConfirm.textContent = "Submit";
        }}
      }}

      document.querySelector('[data-action="submit-leaderboard"]')?.addEventListener("click", () => {{
        renderLeaderboardPreview();
        setLeaderboardMessage(leaderboardError, "");
        setLeaderboardMessage(leaderboardStatus, "");
        leaderboardDialog.showModal();
        leaderboardInput.focus();
        leaderboardInput.select();
      }});
      leaderboardDialog.querySelector("[data-leaderboard-cancel]")?.addEventListener("click", () => {{
        leaderboardDialog.close();
      }});
      leaderboardConfirm?.addEventListener("click", submitToLeaderboard);
      leaderboardInput?.addEventListener("keydown", (event) => {{
        if (event.key === "Enter") {{
          event.preventDefault();
          submitToLeaderboard();
        }}
      }});
      leaderboardDialog.addEventListener("close", () => {{
        leaderboardInput.disabled = false;
        leaderboardConfirm.disabled = false;
        leaderboardConfirm.textContent = "Submit";
      }});
    }}
{wrapped_script}
{script}
  </script>
  <script>
    {canvas_js}
  </script>
  <script>
    const canvasSnapshot = {canvas_json};
    window.__codexStatsCanvasApi = null;
    let canvasLoading;
    async function unpackCanvas(encoded) {{
      const bytes = Uint8Array.from(atob(encoded), ch => ch.charCodeAt(0));
      const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));
      return new Response(stream).json();
    }}
    window.__codexStatsEnsureCanvas = async (active) => {{
        if (!active && !window.__codexStatsCanvasApi && !document.querySelector("[data-canvas-mount][data-live]")) return;
        if (!window.__codexStatsCanvasApi && typeof window.mountAgentCanvas === "function") {{
          const mount = document.querySelector("[data-canvas-mount]");
          let snapshot = canvasSnapshot;
          if (typeof snapshot === "string") {{
            mount.textContent = "Loading session history…";
            try {{
              canvasLoading ??= unpackCanvas(snapshot);
              snapshot = await canvasLoading;
            }} catch {{
              mount.textContent = "This history requires a browser with gzip decompression support.";
              return;
            }}
            if (window.__codexStatsCanvasApi) return;
            active = document.body.dataset.view === "canvas";
            mount.textContent = "";
          }}
          window.__codexStatsCanvasApi = window.mountAgentCanvas({{
            mount,
            snapshot,
            active,
          }});
        }}

      window.__codexStatsCanvasApi?.setActive(active);
    }};
    setActiveView(document.body.dataset.view || "summary");
    reflectActive();
  </script>
  <script>
    (() => {{
      const facts = {insights_json};
      {insights_js}
    }})();
  </script>
</body>
</html>
"""


def _format_policy_dialog() -> str:
    return """  <dialog class="policy-dialog" data-policy-dialog aria-labelledby="policy-title">
    <div class="policy-dialog-shell">
      <div class="policy-dialog-head">
        <div>
          <p class="policy-eyebrow">Agent policy</p>
          <h2 id="policy-title" data-policy-title>Project policy</h2>
          <p class="policy-filename" data-policy-filename></p>
        </div>
        <button class="action-button" type="button" data-policy-close>Close</button>
      </div>
      <pre class="policy-markdown" data-policy-markdown></pre>
      <div class="policy-actions">
        <span class="policy-feedback" data-policy-feedback>Existing AGENTS.md/CLAUDE.md is never changed.</span>
        <button class="action-button" type="button" data-policy-copy>Copy markdown</button>
        <button class="action-button primary" type="button" data-policy-download>Download file</button>
      </div>
    </div>
  </dialog>"""


def _format_leaderboard_dialog() -> str:
    return """  <dialog class="leaderboard-dialog" data-leaderboard-dialog>
    <form method="dialog" class="leaderboard-form">
      <h2>Submit to the leaderboard</h2>
      <p class="leaderboard-note">Pick a public name. Submitting again from this machine updates your existing record.</p>
      <label class="leaderboard-label" for="leaderboard-username">Username</label>
      <input class="leaderboard-input" id="leaderboard-username" name="username" type="text" maxlength="20"
             pattern="[A-Za-z0-9_-]{1,20}" autocomplete="off" spellcheck="false" placeholder="ada_lovelace"
             data-leaderboard-username>
      <p class="leaderboard-preview" data-leaderboard-preview></p>
      <p class="leaderboard-error" data-leaderboard-error hidden></p>
      <p class="leaderboard-status" data-leaderboard-status hidden></p>
      <div class="leaderboard-actions">
        <button class="action-button" type="button" data-leaderboard-cancel>Cancel</button>
        <button class="action-button primary" type="button" data-leaderboard-confirm>Submit</button>
      </div>
    </form>
  </dialog>"""


def _format_wrapped_css() -> str:
    return """
    .wrapped-open-button {
      background: linear-gradient(135deg, var(--accent), var(--accent-2));
      color: #fffaf2;
      font-weight: 800;
      border: 1px solid rgba(80, 93, 240, 0.28);
      box-shadow: 0 10px 24px rgba(75, 56, 40, 0.14);
    }
    .wrapped-dialog {
      width: min(920px, calc(100vw - 24px));
      max-height: min(92vh, 860px);
      padding: 0;
      border: 1px solid rgba(72, 53, 36, 0.14);
      border-radius: 32px;
      background:
        radial-gradient(circle at 12% 10%, rgba(80, 93, 240, 0.16), transparent 28%),
        radial-gradient(circle at 88% 8%, rgba(212, 106, 38, 0.14), transparent 26%),
        linear-gradient(180deg, #fffaf1 0%, var(--bg) 54%, var(--bg-deep) 100%);
      color: var(--ink);
      box-shadow: 0 40px 120px rgba(75, 56, 40, 0.22);
      overflow: hidden;
    }
    .wrapped-dialog[open] {
      animation: wrapped-dialog-in 360ms cubic-bezier(0.2, 0.8, 0.2, 1) both;
    }
    .wrapped-dialog::backdrop {
      background: rgba(48, 36, 28, 0.38);
      backdrop-filter: blur(8px);
    }
    .wrapped-intro,
    .wrapped-stage {
      position: relative;
      padding: 44px clamp(22px, 5vw, 52px);
    }
    .wrapped-intro {
      min-height: min(58vh, 500px);
      display: flex;
      flex-direction: column;
      justify-content: center;
    }
    .wrapped-stage {
      min-height: min(76vh, 720px);
      max-height: min(88vh, 820px);
      display: flex;
      flex-direction: column;
      justify-content: center;
      overflow-y: auto;
    }
    .wrapped-intro[hidden],
    .wrapped-stage[hidden],
    .wrapped-reveal[hidden],
    .wrapped-empty[hidden] {
      display: none !important;
    }
    .wrapped-close {
      position: absolute;
      top: 16px;
      right: 16px;
      z-index: 5;
      width: 38px;
      height: 38px;
      padding: 0;
      border-radius: 999px;
      background: rgba(255, 250, 242, 0.92);
      color: var(--ink);
      border: 1px solid rgba(72, 53, 36, 0.14);
      font-size: 24px;
      line-height: 34px;
      text-align: center;
      box-shadow: 0 8px 20px rgba(75, 56, 40, 0.08);
    }
    .wrapped-kicker {
      margin: 0 0 12px;
      color: var(--accent);
      text-transform: uppercase;
      letter-spacing: 0.18em;
      font-size: 0.74rem;
      font-weight: 800;
    }
    .wrapped-intro h2,
    .wrapped-headline {
      color: var(--ink);
      font-family: var(--font-display);
    }
    .wrapped-intro h2 {
      margin: 0;
      max-width: 12ch;
      font-size: clamp(2.4rem, 6vw, 4.6rem);
      line-height: 0.95;
      letter-spacing: -0.035em;
    }
    .wrapped-lede {
      margin: 18px 0 0;
      max-width: 54ch;
      color: var(--muted);
      font-size: 1rem;
      line-height: 1.65;
    }
    .wrapped-prompt-actions,
    .wrapped-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
      margin-top: 26px;
    }
    .wrapped-primary,
    .wrapped-secondary,
    .wrapped-ghost {
      padding: 13px 20px;
      font-weight: 800;
      border-radius: 999px;
    }
    .wrapped-primary {
      background: linear-gradient(135deg, var(--accent), #139084);
      color: #fffaf2;
      border: 1px solid rgba(80, 93, 240, 0.24);
      box-shadow: 0 12px 28px rgba(80, 93, 240, 0.2);
    }
    .wrapped-secondary {
      background: rgba(255, 250, 242, 0.92);
      color: var(--accent-2);
      border: 1px solid rgba(212, 106, 38, 0.22);
      box-shadow: 0 8px 20px rgba(75, 56, 40, 0.06);
    }
    .wrapped-ghost {
      background: rgba(255, 250, 242, 0.72);
      color: var(--ink);
      border: 1px solid rgba(72, 53, 36, 0.14);
    }
    .wrapped-primary:disabled,
    .wrapped-secondary:disabled,
    .wrapped-ghost:disabled {
      cursor: not-allowed;
      opacity: 0.56;
      box-shadow: none;
    }
    .wrapped-empty {
      margin: 18px 0 0;
      padding: 14px 16px;
      border: 1px solid rgba(212, 106, 38, 0.18);
      border-radius: 16px;
      background: rgba(255, 250, 242, 0.78);
      color: var(--muted);
      font-size: 0.92rem;
      line-height: 1.5;
    }
    .wrapped-orbit {
      position: absolute;
      inset: 0;
      overflow: hidden;
      pointer-events: none;
    }
    .wrapped-orbit span {
      position: absolute;
      width: 360px;
      height: 360px;
      border-radius: 999px;
      filter: blur(14px);
      opacity: 0.26;
      animation: wrapped-drift 13s ease-in-out infinite alternate;
    }
    .wrapped-orbit span:nth-child(1) {
      left: -140px;
      top: -120px;
      background: radial-gradient(circle, rgba(80, 93, 240, 0.55), rgba(80, 93, 240, 0));
    }
    .wrapped-orbit span:nth-child(2) {
      right: -120px;
      top: 8%;
      background: radial-gradient(circle, rgba(212, 106, 38, 0.42), rgba(212, 106, 38, 0));
      animation-delay: -4s;
    }
    .wrapped-orbit span:nth-child(3) {
      left: 32%;
      bottom: -200px;
      background: radial-gradient(circle, rgba(80, 93, 240, 0.22), rgba(80, 93, 240, 0));
      animation-delay: -8s;
    }
    .wrapped-counter {
      position: relative;
      z-index: 1;
      margin-top: 4px;
      max-width: 100%;
      font-size: clamp(3rem, 11vw, 6.8rem);
      line-height: 0.95;
      font-weight: 800;
      letter-spacing: -0.06em;
      font-variant-numeric: tabular-nums;
      overflow-wrap: anywhere;
      transform-origin: left center;
      will-change: transform, filter, background-position;
      background: linear-gradient(90deg, var(--accent), #1a9d90 52%, var(--accent-2));
      background-size: 200% 100%;
      background-position: 0% 50%;
      -webkit-background-clip: text;
      background-clip: text;
      color: transparent;
      filter: drop-shadow(0 8px 20px rgba(80, 93, 240, 0.12));
    }
    .wrapped-stage.is-counting .wrapped-counter {
      animation: wrapped-counter-pulse 1.7s ease-in-out infinite;
    }
    .wrapped-stage.is-settled .wrapped-counter {
      animation: wrapped-counter-settle 720ms cubic-bezier(0.2, 0.9, 0.2, 1) both;
    }
    .wrapped-counter-caption {
      position: relative;
      z-index: 1;
      margin: 16px 0 0;
      color: var(--muted);
      font-size: 0.94rem;
    }
    .wrapped-reveal {
      position: relative;
      z-index: 1;
      margin-top: 30px;
    }
    .wrapped-reveal.is-visible {
      animation: wrapped-reveal-in 520ms cubic-bezier(0.2, 0.8, 0.2, 1) both;
    }
    .wrapped-headline {
      margin: 0;
      max-width: 30ch;
      font-size: clamp(1.35rem, 3vw, 2rem);
      line-height: 1.3;
    }
    .wrapped-stats {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
      margin-top: 22px;
    }
    .wrapped-stat {
      min-width: 0;
      padding: 16px;
      border: 1px solid rgba(72, 53, 36, 0.12);
      border-radius: 20px;
      background: rgba(255, 252, 246, 0.84);
      box-shadow: 0 10px 24px rgba(75, 56, 40, 0.06);
      animation: wrapped-card-in 500ms cubic-bezier(0.2, 0.8, 0.2, 1) backwards;
      animation-delay: calc(var(--i, 0) * 70ms);
    }
    .wrapped-stat span {
      display: block;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.1em;
      font-size: 0.7rem;
      font-weight: 800;
    }
    .wrapped-stat strong {
      display: block;
      margin-top: 8px;
      color: var(--ink);
      font-size: clamp(1.18rem, 2.5vw, 1.65rem);
      line-height: 1.14;
      overflow-wrap: anywhere;
    }
    .wrapped-stat small {
      display: block;
      margin-top: 6px;
      color: var(--muted);
      font-size: 0.8rem;
      line-height: 1.4;
    }
    .wrapped-tools {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      margin-top: 16px;
    }
    .wrapped-tools-label {
      color: var(--muted);
      font-size: 0.72rem;
      font-weight: 800;
      letter-spacing: 0.1em;
      text-transform: uppercase;
    }
    .wrapped-tool {
      padding: 7px 11px;
      border: 1px solid rgba(80, 93, 240, 0.16);
      border-radius: 999px;
      background: rgba(80, 93, 240, 0.08);
      color: var(--accent);
      font-size: 0.8rem;
      font-weight: 700;
    }
    .wrapped-share-status {
      margin: 14px 0 0;
      color: var(--accent);
      font-size: 0.85rem;
      font-weight: 700;
    }
    .wrapped-share-status[hidden] {
      display: none !important;
    }
    .wrapped-share-links {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 10px;
    }
    .wrapped-share-links[hidden] {
      display: none !important;
    }
    .wrapped-share-links a {
      padding: 8px 12px;
      border: 1px solid rgba(80, 93, 240, 0.22);
      border-radius: 999px;
      background: rgba(255, 250, 242, 0.86);
      color: var(--accent);
      font-size: 0.82rem;
      font-weight: 800;
      text-decoration: none;
    }
    .wrapped-share-links a:hover {
      background: rgba(80, 93, 240, 0.08);
      text-decoration: none;
    }
    .wrapped-actions button.is-done {
      border-color: rgba(80, 93, 240, 0.34);
      box-shadow: 0 0 0 3px rgba(80, 93, 240, 0.12), 0 10px 24px rgba(80, 93, 240, 0.12);
    }
    .wrapped-actions button:disabled {
      cursor: wait;
      opacity: 0.66;
    }
    .wrapped-confetti {
      position: absolute;
      inset: 0;
      z-index: 4;
      overflow: hidden;
      pointer-events: none;
    }
    .wrapped-confetti span {
      position: absolute;
      top: -14px;
      left: var(--x);
      width: 7px;
      height: 13px;
      border-radius: 2px;
      background: var(--color);
      opacity: 0;
      animation: wrapped-confetti-drop var(--duration) var(--delay) cubic-bezier(0.2, 0.7, 0.3, 1) both;
    }
    .wrapped-footnote {
      margin: 18px 0 0;
      color: var(--muted);
      font-size: 0.8rem;
    }
    .wrapped-footnote a {
      color: var(--accent);
    }
    @keyframes wrapped-dialog-in {
      from { opacity: 0; transform: translateY(18px) scale(0.97); }
      to { opacity: 1; transform: translateY(0) scale(1); }
    }
    @keyframes wrapped-reveal-in {
      from { opacity: 0; transform: translateY(16px); }
      to { opacity: 1; transform: translateY(0); }
    }
    @keyframes wrapped-card-in {
      from { opacity: 0; transform: translateY(12px) scale(0.98); }
      to { opacity: 1; transform: translateY(0) scale(1); }
    }
    @keyframes wrapped-counter-pulse {
      0%, 100% {
        filter: drop-shadow(0 8px 18px rgba(80, 93, 240, 0.12));
        transform: scale(0.995);
      }
      50% {
        filter: drop-shadow(0 12px 28px rgba(212, 106, 38, 0.18));
        transform: scale(1.006);
      }
    }
    @keyframes wrapped-counter-settle {
      0% {
        transform: scale(0.972);
        background-position: 0% 50%;
        filter: drop-shadow(0 8px 18px rgba(80, 93, 240, 0.14));
      }
      42% {
        transform: scale(1.03);
        background-position: 72% 50%;
        filter: drop-shadow(0 14px 30px rgba(212, 106, 38, 0.2));
      }
      100% {
        transform: scale(1);
        background-position: 100% 50%;
        filter: drop-shadow(0 8px 20px rgba(80, 93, 240, 0.12));
      }
    }
    @keyframes wrapped-confetti-drop {
      0% { opacity: 0; transform: translate3d(0, 0, 0) rotate(0deg) scale(0.8); }
      10% { opacity: 1; }
      100% {
        opacity: 0;
        transform: translate3d(var(--drift), 520px, 0) rotate(var(--spin)) scale(1);
      }
    }
    @keyframes wrapped-drift {
      from { transform: translate3d(0, 0, 0) scale(1); }
      to { transform: translate3d(22px, -18px, 0) scale(1.08); }
    }
    @media (max-width: 720px) {
      .wrapped-intro,
      .wrapped-stage {
        padding: 36px 22px;
      }
      .wrapped-stats {
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }
    }
    @media (max-width: 460px) {
      .wrapped-dialog {
        border-radius: 22px;
      }
      .wrapped-stats {
        grid-template-columns: 1fr;
      }
      .wrapped-actions > * {
        flex: 1 1 100%;
      }
    }
"""


def _format_wrapped_dialog(*, demo: bool = False) -> str:
    intro = (
        "Explore the all-time totals for the fictional sessions in this demo."
        if demo else "A quick, private look back at everything you and your coding agents built together. Nothing leaves this machine."
    )
    return f"""  <dialog class="wrapped-dialog" data-wrapped-dialog aria-labelledby="wrapped-title">
    <div class="wrapped-intro" data-wrapped-intro>
      <button class="wrapped-close" type="button" data-wrapped-close aria-label="Close wrapped">×</button>
      <p class="wrapped-kicker">Codex Stats Wrapped</p>
      <h2 id="wrapped-title">Your tokens have a story.</h2>
      <p class="wrapped-lede">{intro}</p>
      <div class="wrapped-prompt-actions">
        <button class="wrapped-primary" type="button" data-wrapped-go>Show my wrap</button>
        <button class="wrapped-ghost" type="button" data-wrapped-close>Maybe later</button>
      </div>
      <p class="wrapped-empty" data-wrapped-empty hidden>No token history yet. Run a coding session, then reopen the dashboard.</p>
    </div>
    <div class="wrapped-stage" data-wrapped-stage hidden>
      <button class="wrapped-close" type="button" data-wrapped-close aria-label="Close wrapped">×</button>
      <div class="wrapped-confetti" data-wrapped-confetti aria-hidden="true"></div>
      <div class="wrapped-orbit" aria-hidden="true"><span></span><span></span><span></span></div>
      <p class="wrapped-kicker">All-time tokens{' · Fictional data' if demo else ''}</p>
      <div class="wrapped-counter" data-wrapped-counter>0</div>
      <p class="wrapped-counter-caption" data-wrapped-caption>Counting every request, cache read, and reply…</p>
      <div class="wrapped-reveal" data-wrapped-reveal hidden>
        <p class="wrapped-headline" data-wrapped-headline></p>
        <p class="wrapped-reason" data-wrapped-reason></p>
        <div class="wrapped-stats" data-wrapped-stats></div>
        <div class="wrapped-tools" data-wrapped-tools></div>
        <div class="wrapped-actions">
          <button class="wrapped-primary" type="button" data-wrapped-copy>Copy wrapped image</button>
          <button class="wrapped-secondary" type="button" data-wrapped-share="x">Share on X</button>
          <button class="wrapped-secondary" type="button" data-wrapped-share="linkedin">Share on LinkedIn</button>
          <button class="wrapped-ghost" type="button" data-wrapped-download>Save image</button>
          <button class="wrapped-ghost" type="button" data-wrapped-replay>Replay</button>
          <button class="wrapped-ghost" type="button" data-wrapped-close>Close</button>
        </div>
        <p class="wrapped-share-status" data-wrapped-share-status hidden></p>
        <div class="wrapped-share-links" data-wrapped-share-links hidden>
          <a href="#" target="_blank" rel="noreferrer" data-wrapped-open="x">Open X</a>
          <a href="#" target="_blank" rel="noreferrer" data-wrapped-open="linkedin">Open LinkedIn</a>
        </div>
        <p class="wrapped-footnote">Built with <a href="https://pypi.org/project/codex-stats/" target="_blank" rel="noreferrer">codex-stats on PyPI</a>. Your dashboard, your data.</p>
      </div>
    </div>
  </dialog>"""


def _format_wrapped_script(payload_json: str) -> str:
    return """
    const wrappedData = __WRAPPED_DATA__;
    const wrappedDialog = document.querySelector("[data-wrapped-dialog]");
    if (wrappedData && wrappedDialog) {
      const wrappedIntro = wrappedDialog.querySelector("[data-wrapped-intro]");
      const wrappedStage = wrappedDialog.querySelector("[data-wrapped-stage]");
      const wrappedGo = wrappedDialog.querySelector("[data-wrapped-go]");
      const wrappedCounter = wrappedDialog.querySelector("[data-wrapped-counter]");
      const wrappedCaption = wrappedDialog.querySelector("[data-wrapped-caption]");
      const wrappedReveal = wrappedDialog.querySelector("[data-wrapped-reveal]");
      const wrappedHeadline = wrappedDialog.querySelector("[data-wrapped-headline]");
      const wrappedStats = wrappedDialog.querySelector("[data-wrapped-stats]");
      const wrappedTools = wrappedDialog.querySelector("[data-wrapped-tools]");
      const wrappedEmpty = wrappedDialog.querySelector("[data-wrapped-empty]");
      const wrappedShareStatus = wrappedDialog.querySelector("[data-wrapped-share-status]");
      const wrappedShareLinks = wrappedDialog.querySelector("[data-wrapped-share-links]");
      const wrappedConfetti = wrappedDialog.querySelector("[data-wrapped-confetti]");
      const wrappedNumber = new Intl.NumberFormat("en-US");
      const wrappedCompact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
      const wrappedHasData = Number(wrappedData.totalTokens) > 0;
      const wrappedFont = 'ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';
      const wrappedSerif = 'Georgia, "Iowan Old Style", "Palatino Linotype", serif';
      let wrappedAnimation = 0;
      let wrappedShareBlob = null;
      let wrappedSharePromise = null;

      function addWrappedStat(label, value, hint) {
        if (!wrappedStats) return;
        const card = document.createElement("div");
        card.className = "wrapped-stat";
        card.style.setProperty("--i", String(wrappedStats.children.length));
        const labelNode = document.createElement("span");
        labelNode.textContent = label;
        const valueNode = document.createElement("strong");
        valueNode.textContent = value;
        card.append(labelNode, valueNode);
        if (hint) {
          const hintNode = document.createElement("small");
          hintNode.textContent = hint;
          card.append(hintNode);
        }
        wrappedStats.appendChild(card);
      }

      function buildWrappedContent() {
        if (!wrappedStats || wrappedStats.childElementCount) return;
        const sessions = Number(wrappedData.sessions) || 0;
        const requests = Number(wrappedData.requests) || 0;
        const streak = Number(wrappedData.longestStreakDays) || 0;
        const peak = [wrappedData.peakDay, wrappedData.peakHour].filter(Boolean).join(" · ");
        addWrappedStat("Sessions", wrappedNumber.format(sessions), wrappedNumber.format(requests) + " requests");
        addWrappedStat("Estimated spend", "$" + (Number(wrappedData.estimatedCost) || 0).toFixed(2), "from local rates");
        addWrappedStat("Top model", wrappedData.topModel || "Not recorded", "most used");
        addWrappedStat(
          "Main project",
          wrappedData.topProject || "Not recorded",
          wrappedData.topProjectTokens
            ? wrappedCompact.format(Number(wrappedData.topProjectTokens) || 0) + " tokens"
            : "your biggest workspace"
        );
        addWrappedStat(
          "Longest streak",
          streak > 0 ? wrappedNumber.format(streak) + (streak === 1 ? " day" : " days") : "—",
          "in a row"
        );
        addWrappedStat("Peak time", peak || "Still learning", "your busiest window");
        const tools = Array.isArray(wrappedData.tools)
          ? wrappedData.tools.filter((tool) => tool && Number(tool.tokens) > 0)
          : [];
        const totalToolTokens = tools.reduce((sum, tool) => sum + (Number(tool.tokens) || 0), 0);
        if (wrappedTools && tools.length) {
          const toolsLabel = document.createElement("span");
          toolsLabel.className = "wrapped-tools-label";
          toolsLabel.textContent = "Tool mix";
          wrappedTools.appendChild(toolsLabel);
          tools.forEach((tool) => {
            const chip = document.createElement("span");
            chip.className = "wrapped-tool";
            const share = totalToolTokens ? Math.round(((Number(tool.tokens) || 0) / totalToolTokens) * 100) : 0;
            chip.textContent = (tool.label || "Tool") + " " + share + "%";
            wrappedTools.appendChild(chip);
          });
        }
      }

      function wrappedShareText() {
        const total = wrappedCompact.format(Number(wrappedData.totalTokens) || 0);
        const parts = [
          wrappedData.demo ? "codex-stats demo · " + total + " fictional tokens." : "I've moved " + total + " tokens with AI coding agents.",
          wrappedNumber.format(Number(wrappedData.sessions) || 0) + " sessions · " +
            wrappedNumber.format(Number(wrappedData.requests) || 0) + " requests · $" +
            (Number(wrappedData.estimatedCost) || 0).toFixed(2) + " estimated spend."
        ];
        if (wrappedData.personality) parts.push("Coding style · " + wrappedData.personality.name + ".");
        parts.push("Track yours with codex-stats:");
        return parts.join(" ");
      }

      function setWrappedShareStatus(message, options = {}) {
        if (!wrappedShareStatus) return;
        wrappedShareStatus.textContent = message || "";
        wrappedShareStatus.hidden = !message;
        if (wrappedShareLinks) {
          wrappedShareLinks.hidden = !options.links;
          if (options.links) {
            wrappedShareLinks.querySelectorAll("[data-wrapped-open]").forEach((link) => {
              link.href = wrappedShareTarget(link.dataset.wrappedOpen);
            });
          }
        }
      }

      function pulseWrappedButton(button, label) {
        if (!button) return;
        if (!button.dataset.wrappedLabel) button.dataset.wrappedLabel = button.textContent;
        button.textContent = label;
        button.classList.add("is-done");
        clearTimeout(button.wrappedResetTimer);
        button.wrappedResetTimer = setTimeout(() => {
          button.textContent = button.dataset.wrappedLabel;
          button.classList.remove("is-done");
        }, 1800);
      }

      function burstWrappedConfetti() {
        if (!wrappedConfetti) return;
        if (window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches) return;
        wrappedConfetti.replaceChildren();
        const colors = ["#505df0", "#d46a26", "#f0a868", "#7be0ce", "#f6d9a2"];
        for (let index = 0; index < 24; index += 1) {
          const piece = document.createElement("span");
          piece.style.setProperty("--x", (4 + Math.random() * 92).toFixed(2) + "%");
          piece.style.setProperty("--drift", (Math.random() * 120 - 60).toFixed(0) + "px");
          piece.style.setProperty("--spin", (Math.random() * 620 - 310).toFixed(0) + "deg");
          piece.style.setProperty("--delay", (Math.random() * 0.28).toFixed(2) + "s");
          piece.style.setProperty("--duration", (1.25 + Math.random() * 0.65).toFixed(2) + "s");
          piece.style.setProperty("--color", colors[index % colors.length]);
          wrappedConfetti.appendChild(piece);
        }
        setTimeout(() => wrappedConfetti.replaceChildren(), 2400);
      }

      function wrappedRoundRect(context, x, y, width, height, radius) {
        const r = Math.min(radius, width / 2, height / 2);
        context.beginPath();
        context.moveTo(x + r, y);
        context.lineTo(x + width - r, y);
        context.quadraticCurveTo(x + width, y, x + width, y + r);
        context.lineTo(x + width, y + height - r);
        context.quadraticCurveTo(x + width, y + height, x + width - r, y + height);
        context.lineTo(x + r, y + height);
        context.quadraticCurveTo(x, y + height, x, y + height - r);
        context.lineTo(x, y + r);
        context.quadraticCurveTo(x, y, x + r, y);
        context.closePath();
      }

      function fitWrappedText(context, text, maxWidth, size, weight, family) {
        let value = String(text || "");
        context.font = weight + " " + size + "px " + family;
        while (value.length > 1 && context.measureText(value).width > maxWidth) {
          value = value.slice(0, -2) + "…";
        }
        return value;
      }

      const wrappedQrRows = [
        "11111110000111111011001111111",
        "10000010100100111001101000001",
        "10111010001100011000001011101",
        "10111010000111011011001011101",
        "10111010111000110001001011101",
        "10000010010011010111001000001",
        "11111110101010101010101111111",
        "00000000011101011100000000000",
        "10101010011000100111100010010",
        "10100001101010001000111101001",
        "01110011011101000100010110111",
        "01011000000100010110111110010",
        "01110111000110001101111001011",
        "11100000011001001100111001001",
        "00011011011010101110110011011",
        "11000000000001111110001101010",
        "00011011011110100100011101011",
        "00101100011000101000101001101",
        "10000110001011000100101110011",
        "01010000111010000111011111010",
        "10101110101010000100111110000",
        "00000000101111001100100010111",
        "11111110011000100001101011011",
        "10000010011001111100100011000",
        "10111010101110111100111110011",
        "10111010010000100100100010111",
        "10111010101000001001000111001",
        "10000010010101010111100100010",
        "11111110101110110100110011011",
      ];

      function renderWrappedCard() {
        return new Promise((resolve) => {
          const canvas = document.createElement("canvas");
          canvas.width = 1200;
          canvas.height = 630;
          const context = canvas.getContext("2d");
          if (!context) {
            resolve(null);
            return;
          }
          const background = context.createLinearGradient(0, 0, 1200, 630);
          background.addColorStop(0, "#f9faff");
          background.addColorStop(0.54, "#eef1ff");
          background.addColorStop(1, "#dbdfff");
          context.fillStyle = background;
          context.fillRect(0, 0, 1200, 630);
          function orb(x, y, radius, color) {
            const glow = context.createRadialGradient(x, y, 0, x, y, radius);
            glow.addColorStop(0, color);
            glow.addColorStop(1, "rgba(246, 239, 227, 0)");
            context.fillStyle = glow;
            context.fillRect(x - radius, y - radius, radius * 2, radius * 2);
          }
          orb(140, 70, 360, "rgba(80, 93, 240, 0.16)");
          orb(1080, 40, 320, "rgba(18, 198, 176, 0.14)");
          orb(840, 700, 380, "rgba(80, 93, 240, 0.1)");

          context.fillStyle = "#3944c9";
          context.font = "800 23px " + wrappedFont;
          context.fillText(wrappedData.demo ? "CODEX STATS WRAPPED · DEMO" : "CODEX STATS WRAPPED", 72, 88);
          const generated = wrappedData.generatedAt ? new Date(wrappedData.generatedAt) : null;
          const snapshot = generated && !Number.isNaN(generated.getTime())
            ? "All-time snapshot · " + generated.toLocaleDateString("en-US", {
              month: "short",
              day: "numeric",
              year: "numeric",
            })
            : "All-time snapshot";
          context.textAlign = "right";
          context.fillStyle = "rgba(57, 69, 102, 0.8)";
          context.font = "700 18px " + wrappedFont;
          context.fillText(snapshot.toUpperCase(), 1128, 88);
          context.textAlign = "left";

          const total = Number(wrappedData.totalTokens) || 0;
          const totalText = fitWrappedText(context, wrappedCompact.format(total), 590, 148, "800", wrappedFont);
          const totalFill = context.createLinearGradient(72, 120, 980, 250);
          totalFill.addColorStop(0, "#3944c9");
          totalFill.addColorStop(0.52, "#505df0");
          totalFill.addColorStop(1, "#3944c9");
          context.fillStyle = totalFill;
          context.font = "800 148px " + wrappedFont;
          context.fillText(totalText, 68, 238, 590);
          context.textAlign = "right";
          context.fillStyle = "#505df0";
          context.font = "700 20px " + wrappedFont;
          context.fillText("CODING STYLE", 1128, 170);
          context.fillStyle = "#10152e";
          context.font = "800 48px " + wrappedFont;
          context.fillText(wrappedData.personality.name, 1128, 234, 464);
          context.textAlign = "left";
          context.fillStyle = "rgba(57, 69, 102, 0.82)";
          context.font = "600 27px " + wrappedFont;
          context.fillText(wrappedNumber.format(total) + " all-time tokens", 72, 286);

          const sessions = Number(wrappedData.sessions) || 0;
          const requests = Number(wrappedData.requests) || 0;
          const cost = Number(wrappedData.estimatedCost) || 0;
          const stats = [
            ["SESSIONS", wrappedNumber.format(sessions)],
            ["REQUESTS", wrappedNumber.format(requests)],
            ["EST. SPEND", "$" + cost.toFixed(2)],
            ["TOP MODEL", wrappedData.topModel || "Not recorded"],
          ];
          const gap = 18;
          const cardWidth = (1056 - gap * 3) / 4;
          stats.forEach(([label, value], index) => {
            const x = 72 + index * (cardWidth + gap);
            const y = 330;
            wrappedRoundRect(context, x, y, cardWidth, 118, 20);
            context.fillStyle = "rgba(255, 255, 255, 0.82)";
            context.fill();
            context.strokeStyle = "rgba(72, 53, 36, 0.12)";
            context.lineWidth = 1.5;
            context.stroke();
            context.fillStyle = "rgba(57, 69, 102, 0.84)";
            context.font = "800 16px " + wrappedFont;
            context.fillText(label, x + 18, y + 34);
            context.fillStyle = "#10152e";
            const fitted = fitWrappedText(context, value, cardWidth - 36, 32, "800", wrappedFont);
            context.font = "800 32px " + wrappedFont;
            context.fillText(fitted, x + 18, y + 82);
          });

          const qrCell = 4;
          const qrPad = 12;
          const qrSize = wrappedQrRows.length * qrCell;
          const qrBox = qrSize + qrPad * 2;
          const qrX = 1128 - qrBox;
          const qrY = 462;
          wrappedRoundRect(context, qrX, qrY, qrBox, qrBox, 16);
          context.fillStyle = "#fffaf2";
          context.fill();
          context.strokeStyle = "rgba(72, 53, 36, 0.12)";
          context.lineWidth = 1.5;
          context.stroke();
          context.fillStyle = "#1f1a17";
          wrappedQrRows.forEach((row, rowIndex) => {
            for (let column = 0; column < row.length; column += 1) {
              if (row[column] === "1") {
                context.fillRect(
                  qrX + qrPad + column * qrCell,
                  qrY + qrPad + rowIndex * qrCell,
                  qrCell,
                  qrCell
                );
              }
            }
          });

          const streak = Number(wrappedData.longestStreakDays) || 0;
          const peak = [wrappedData.peakDay, wrappedData.peakHour].filter(Boolean).join(" · ");
          const highlightParts = [];
          if (streak > 0) highlightParts.push(wrappedNumber.format(streak) + "-day streak");
          if (peak) highlightParts.push("Peak " + peak);
          const tools = Array.isArray(wrappedData.tools)
            ? wrappedData.tools.filter((tool) => tool && Number(tool.tokens) > 0)
            : [];
          const totalToolTokens = tools.reduce((sum, tool) => sum + (Number(tool.tokens) || 0), 0);
          const toolText = tools.map((tool) => {
            const share = totalToolTokens ? Math.round(((Number(tool.tokens) || 0) / totalToolTokens) * 100) : 0;
            return (tool.label || "Tool") + " " + share + "%";
          }).join(" · ");
          context.fillStyle = "rgba(31, 26, 23, 0.82)";
          context.font = "600 23px " + wrappedFont;
          const highlights = fitWrappedText(context, highlightParts.join(" · "), 860, 23, "600", wrappedFont);
          context.fillText(highlights, 72, 504);
          if (toolText) {
            context.fillStyle = "rgba(108, 98, 88, 0.9)";
            context.font = "600 21px " + wrappedFont;
            context.fillText(fitWrappedText(context, "Tool mix · " + toolText, 860, 21, "600", wrappedFont), 72, 540);
          }
          context.fillStyle = "#505df0";
          context.font = "800 21px " + wrappedFont;
          context.fillText("codex-stats on PyPI", 72, 592);
          context.fillStyle = "rgba(108, 98, 88, 0.82)";
          context.font = "600 20px " + wrappedFont;
          context.fillText("pypi.org/project/codex-stats", 304, 592);
          canvas.toBlob((blob) => resolve(blob), "image/png");
        });
      }

      function getWrappedShareBlob() {
        if (wrappedShareBlob) return Promise.resolve(wrappedShareBlob);
        if (!wrappedSharePromise) {
          wrappedSharePromise = renderWrappedCard()
            .then((blob) => {
              wrappedShareBlob = blob;
              return blob;
            })
            .catch(() => null);
        }
        return wrappedSharePromise;
      }

      function downloadWrappedImage(blob) {
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "codex-stats-wrapped-" + exportTimestamp() + ".png";
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }

      async function copyWrappedBlob(blob) {
        try {
          if (navigator.clipboard?.write && window.ClipboardItem) {
            await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
            return true;
          }
        } catch (error) {
          return false;
        }
        return false;
      }

      async function copyWrappedImage(button) {
        if (!wrappedHasData) return;
        if (button) button.disabled = true;
        setWrappedShareStatus("Preparing your wrapped image…");
        try {
          const blob = await getWrappedShareBlob();
          if (!blob) {
            setWrappedShareStatus("Could not create the wrapped image.");
            return;
          }
          const copied = await copyWrappedBlob(blob);
          if (!copied) downloadWrappedImage(blob);
          pulseWrappedButton(button, copied ? "Copied" : "Image saved");
          setWrappedShareStatus(
            copied
              ? "Wrapped image copied — paste it into X, LinkedIn, or anywhere."
              : "Clipboard unavailable — image saved instead.",
            { links: true }
          );
        } finally {
          if (button) button.disabled = false;
        }
      }

      function wrappedShareTarget(network) {
        const url = wrappedData.pypiUrl || "https://pypi.org/project/codex-stats/";
        const text = wrappedShareText() + " " + url;
        return network === "linkedin"
          ? "https://www.linkedin.com/feed/?shareActive=true&text=" + encodeURIComponent(text)
          : "https://twitter.com/intent/tweet?text=" + encodeURIComponent(wrappedShareText()) +
            "&url=" + encodeURIComponent(url);
      }

      async function openWrappedShare(network, button) {
        if (!wrappedHasData) return;
        if (button) button.disabled = true;
        setWrappedShareStatus("Preparing your wrapped image…");
        try {
          const blob = await getWrappedShareBlob();
          if (!blob) {
            setWrappedShareStatus("Could not create the wrapped image. Use the links below.", { links: true });
            return;
          }
          const file = new File([blob], "codex-stats-wrapped.png", { type: "image/png" });
          if (navigator.canShare?.({ files: [file] }) && navigator.share) {
            try {
              await navigator.share({
                files: [file],
                text: wrappedShareText(),
                url: wrappedData.pypiUrl || "https://pypi.org/project/codex-stats/",
              });
              pulseWrappedButton(button, "Shared");
              setWrappedShareStatus("Wrapped image shared.");
              return;
            } catch (error) {
              if (error && error.name === "AbortError") {
                setWrappedShareStatus("");
                return;
              }
            }
          }
          setWrappedShareStatus("Copying your wrapped image…");
          const copied = await copyWrappedBlob(blob);
          if (!copied) downloadWrappedImage(blob);
          pulseWrappedButton(button, copied ? "Image copied" : "Image saved");
          setWrappedShareStatus(
            copied
              ? "Wrapped image copied — open X or LinkedIn to paste it."
              : "Image saved — open X or LinkedIn and attach it.",
            { links: true }
          );
        } finally {
          if (button) button.disabled = false;
        }
      }

      function resetWrapped() {
        wrappedAnimation += 1;
        if (wrappedIntro) wrappedIntro.hidden = false;
        if (wrappedStage) {
          wrappedStage.hidden = true;
          wrappedStage.classList.remove("is-counting", "is-settled");
        }
        if (wrappedReveal) {
          wrappedReveal.hidden = true;
          wrappedReveal.classList.remove("is-visible");
        }
        if (wrappedCounter) wrappedCounter.textContent = "0";
        if (wrappedCaption) wrappedCaption.textContent = "Counting every request, cache read, and reply…";
        if (wrappedGo) {
          wrappedGo.disabled = !wrappedHasData;
          wrappedGo.textContent = wrappedHasData ? "Show my wrap" : "Nothing to wrap yet";
        }
        if (wrappedEmpty) wrappedEmpty.hidden = wrappedHasData;
        if (wrappedConfetti) wrappedConfetti.replaceChildren();
        setWrappedShareStatus("");
      }

      function revealWrapped() {
        if (wrappedStage) {
          wrappedStage.classList.remove("is-counting");
          wrappedStage.classList.add("is-settled");
        }
        if (wrappedCaption) wrappedCaption.textContent = "All-time total";
        if (wrappedReveal) {
          wrappedReveal.hidden = false;
          wrappedReveal.classList.add("is-visible");
        }
        burstWrappedConfetti();
      }

      function startWrapped() {
        if (!wrappedHasData) return;
        buildWrappedContent();
        getWrappedShareBlob();
        const token = ++wrappedAnimation;
        const target = Number(wrappedData.totalTokens) || 0;
        if (wrappedIntro) wrappedIntro.hidden = true;
        if (wrappedStage) {
          wrappedStage.hidden = false;
          wrappedStage.classList.remove("is-settled");
          wrappedStage.classList.add("is-counting");
        }
        if (wrappedReveal) {
          wrappedReveal.hidden = true;
          wrappedReveal.classList.remove("is-visible");
        }
        if (wrappedCounter) wrappedCounter.textContent = "0";
        if (wrappedCaption) wrappedCaption.textContent = "Counting every request, cache read, and reply…";
        if (wrappedHeadline) {
          wrappedHeadline.textContent = wrappedData.personality.name;
          wrappedDialog.querySelector("[data-wrapped-reason]").textContent = wrappedData.personality.reason;
        }
        const duration = Math.min(3600, Math.max(1800, 1400 + String(Math.trunc(target)).length * 220));
        const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
        if (reduced) {
          if (wrappedCounter) wrappedCounter.textContent = wrappedNumber.format(target);
          revealWrapped();
          return;
        }
        const started = performance.now();
        function frame(now) {
          if (token !== wrappedAnimation) return;
          const progress = Math.min(1, (now - started) / duration);
          const eased = 1 - Math.pow(1 - progress, 4);
          if (wrappedCounter) wrappedCounter.textContent = wrappedNumber.format(Math.round(target * eased));
          if (progress < 1) {
            requestAnimationFrame(frame);
          } else {
            if (wrappedCounter) wrappedCounter.textContent = wrappedNumber.format(target);
            revealWrapped();
          }
        }
        requestAnimationFrame(frame);
      }

      document.querySelector('[data-action="open-wrapped"]')?.addEventListener("click", () => {
        resetWrapped();
        buildWrappedContent();
        if (wrappedHasData) getWrappedShareBlob();
        wrappedDialog.showModal();
      });
      wrappedDialog.querySelectorAll("[data-wrapped-close]").forEach((button) => {
        button.addEventListener("click", () => wrappedDialog.close());
      });
      wrappedGo?.addEventListener("click", startWrapped);
      wrappedDialog.querySelector("[data-wrapped-replay]")?.addEventListener("click", startWrapped);
      wrappedDialog.querySelector("[data-wrapped-copy]")?.addEventListener("click", (event) => {
        copyWrappedImage(event.currentTarget);
      });
      wrappedDialog.querySelectorAll("[data-wrapped-share]").forEach((button) => {
        button.addEventListener("click", () => openWrappedShare(button.dataset.wrappedShare, button));
      });
      wrappedDialog.querySelector("[data-wrapped-download]")?.addEventListener("click", async (event) => {
        if (!wrappedHasData) return;
        const button = event.currentTarget;
        button.disabled = true;
        setWrappedShareStatus("Preparing your wrapped image…");
        try {
          const blob = await getWrappedShareBlob();
          if (!blob) {
            setWrappedShareStatus("Could not create the wrapped image.");
            return;
          }
          downloadWrappedImage(blob);
          pulseWrappedButton(button, "Saved");
          setWrappedShareStatus("Wrapped image saved.");
        } finally {
          button.disabled = false;
        }
      });
      wrappedDialog.addEventListener("close", resetWrapped);
      if (window.location.hash === "#wrapped") {
        resetWrapped();
        wrappedDialog.showModal();
        startWrapped();
      }
    }
""".replace("__WRAPPED_DATA__", payload_json)


def format_dashboard_svg_assets(window: DashboardWindow, *, scope_label: str = "Codex") -> dict[str, str]:
    title = f"{scope_label} Stats {window.label}"
    return {
        "page-card": _format_page_card_svg(window, title),
        "summary-card": _format_summary_card_svg(window, title),
        "cost-card": _format_cost_card_svg(window, title),
        "focus-card": _format_focus_card_svg(window, title),
        "projects-card": _format_projects_card_svg(window, title),
        "heatmap-card": _format_heatmap_card_svg(window, title),
    }



def _render_leaks_panel(window) -> str:
    leaks = getattr(window, 'leaks', None)
    if not leaks or not leaks.entries:
        return ''
    items = ''.join(f'<li>{escape(e.description)}</li>' for e in leaks.entries[:6])
    return f'<section class="panel" data-view="stats"><header class="panel-header"><h2>Leaks</h2></header><div class="panel-body"><ul>{items}</ul></div></section>'

def _render_runway_panel(window) -> str:
    runway = getattr(window, 'runway', None)
    if not runway or runway.status == 'unknown' and not runway.message:
        return ''
    msg = escape(runway.message or f"Status: {runway.status}")
    return f'<section class="panel" data-view="stats"><header class="panel-header"><h2>Runway & Burn</h2></header><div class="panel-body"><p>{msg}</p><p>Burn: ${runway.burn_rate_usd_per_day:.4f}/day (last {runway.days_in_window}d)</p></div></section>'

def _render_efficiency_trend_panel(window) -> str:
    trend = getattr(window, 'efficiency_trend', None)
    if not trend or not trend.points:
        return ''
    rows = ''.join(
        f'<tr><td>{escape(p.label)}</td>'
        f'<td>{f"${p.cost_per_1k_lines:.3f}" if p.cost_per_1k_lines is not None else "—"}</td>'
        f'<td>{f"{p.read_write_ratio:.2f}" if p.read_write_ratio is not None else "—"}</td>'
        f'<td>{f"{p.read_only_cost_share:.0%}" if p.read_only_cost_share is not None else "—"}</td>'
        f'<td>{f"{p.cache_ratio:.0%}" if p.cache_ratio is not None else "—"}</td></tr>'
        for p in trend.points
    )
    return f'<section class="panel" data-view="stats"><header class="panel-header"><h2>Efficiency Trend</h2></header><div class="panel-body"><table class="data-table"><thead><tr><th>Window</th><th>Cost/1k</th><th>Read:Write</th><th>Read-only spend</th><th>Cache</th></tr></thead><tbody>{rows}</tbody></table></div></section>'

def _format_recent_commits(commits: list[RecentCommit], github_url: str | None = None) -> str:
    if not commits:
        return ""
    rows: list[str] = []
    for commit in commits:
        sessions_html = ""
        expand_hint = ""
        if commit.session_details:
            session_rows = "".join(
                _format_commit_session(session) for session in commit.session_details
            )
            sessions_html = (
                '<div class="commit-sessions" data-commit-sessions hidden>'
                f"{session_rows}</div>"
            )
            expand_hint = '<span class="commit-expand-label" data-commit-expand-label>Show sessions</span>'
        row_content = f"""
          <div class="commit-id"><code>{escape(commit.short_hash)}</code><span>{escape(_fmt_short_dt(commit.committed_at))}</span></div>
          <div class="commit-subject">{escape(commit.subject)}</div>
          <div class="commit-cost"><strong>${commit.estimated_cost_usd:.2f}</strong><span>{commit.sessions} session{'s' if commit.sessions != 1 else ''}</span>{expand_hint}</div>
        """
        if commit.session_details:
            row = (
                '<button class="commit-row" type="button" data-commit-toggle '
                f'aria-expanded="false" aria-label="Toggle sessions for {escape(commit.subject)}">'
                f"{row_content}</button>"
            )
        else:
            row = f'<div class="commit-row">{row_content}</div>'
        link = (
            f'<a href="{escape(github_url)}/commit/{escape(commit.hash)}" target="_blank" '
            f'rel="noreferrer">View {escape(commit.short_hash)} on GitHub ↗</a>' if github_url else ""
        )
        rows.append(f'<div class="commit-item" data-commit-item>{row}{link}{sessions_html}</div>')
    return f"""
    <section class="panel recent-commits-panel" aria-label="Recent commits">
      <div class="recent-commits-head">
        <div>
          <p class="section-kicker">Recent commits</p>
          <h2>What work cost</h2>
        </div>
        <p class="panel-hint">Estimated agent spend mapped to the nearest commit by session end time. Expand a commit to see the sessions behind it.</p>
      </div>
      <div class="commit-list">{''.join(rows)}</div>
    </section>
    """


def _format_commit_session(session: CommitSession) -> str:
    started = escape(_fmt_short_dt(session.started_at)) if session.started_at else "unknown time"
    files = ", ".join(session.top_files)
    extra = session.file_count - len(session.top_files)
    if extra > 0:
        files = f"{files} +{extra} more"
    if session.edit_count:
        edit_label = "edit" if session.edit_count == 1 else "edits"
        work = f"{session.edit_count} {edit_label} across {session.file_count} file{'s' if session.file_count != 1 else ''}"
        if files:
            work = f"{work}: {escape(files)}"
    elif session.tool_calls:
        work = f"{session.tool_calls} tool call{'s' if session.tool_calls != 1 else ''}"
        if session.top_tools:
            work = f"{work}: {escape(', '.join(session.top_tools))}"
    else:
        work = "No file edits or tool calls"
    source = escape(source_label(session.source))
    return f"""
      <div class="commit-session">
        <div class="commit-session-main">
          <div class="commit-session-meta"><code>{escape(session.session_id[:10])}</code><span>{started}</span><span>{escape(session.model or 'unknown')}</span><span>{source}</span></div>
          <p>{work}</p>
        </div>
        <div class="commit-session-cost"><strong>${session.estimated_cost_usd:.2f}</strong><span>{session.total_tokens:,} tokens · {session.requests} req</span></div>
      </div>
    """


def _changes(window: DashboardWindow) -> str:
    current, prior = window.summary, window.comparison.previous
    if not current.sessions:
        return ""
    items = []
    if window.key != "all" and prior.sessions:
        cost = _format_project_cost_change(window)
        if cost:
            items.append(cost)
        elif abs(window.comparison.cost_delta_usd) >= 0.005:
            items.append(
                f"<details><summary>Spend changed by ${window.comparison.cost_delta_usd:+,.2f}</summary>"
                f"{escape(prior.label)} · ${prior.estimated_cost_usd:,.2f} → "
                f"{escape(current.label)} · ${current.estimated_cost_usd:,.2f}</details>"
            )
        if current.cache_ratio is not None and prior.cache_ratio is not None and abs(
            current.cache_ratio - prior.cache_ratio
        ) >= 0.01:
            items.append(
                f"<details><summary>Cache reuse {prior.cache_ratio:.1%} → {current.cache_ratio:.1%}</summary>"
                f"{escape(prior.label)} · {prior.cached_input_tokens:,} cached tokens → "
                f"{escape(current.label)} · {current.cached_input_tokens:,} cached tokens</details>"
            )
    top = sorted(window.top_sessions, key=lambda row: row.total_tokens, reverse=True)[:3]
    if top and len(top) < current.sessions and current.total_tokens:
        share = sum(row.total_tokens for row in top) / current.total_tokens
        if 0.4 <= share <= 1:
            rows = "".join(
                f"<li>{escape(row.project_name)} · {escape(row.session_id)} · {row.total_tokens:,} tokens</li>"
                for row in top
            )
            items.append(
                f"<details><summary>{len(top)} of {current.sessions} sessions used {share:.0%} of tokens"
                f"</summary><ul>{rows}</ul></details>"
            )
    if not items:
        return ""
    heading = "What changed?" if prior.sessions and window.key != "all" else "Usage highlights"
    return f'<section class="changes"><h3>{heading}</h3>{"".join(items)}</section>'


def _format_project_cost_change(window: DashboardWindow) -> str:
    change = window.project_cost_change
    if change is None:
        return ""
    delta = window.comparison.cost_delta_usd
    direction = "Up" if delta > 0 else "Down"
    movement = "rose" if delta > 0 else "fell"
    difference = abs(change.current.estimated_cost_usd - change.previous.estimated_cost_usd)
    rows = "".join(
        f'<tr><th scope="row">{escape(label)}</th><td>{entry.sessions:,}</td>'
        f'<td>{entry.total_tokens:,}</td><td>${entry.estimated_cost_usd:,.2f}</td></tr>'
        for label, entry in (
            (window.comparison.current.label, change.current),
            (window.comparison.previous.label, change.previous),
        )
    )
    return f"""
        <details class="cost-change">
          <summary>{direction} ${abs(delta):,.2f} vs. {escape(window.comparison.previous.label)}.
            Spend on <strong>{escape(change.name)}</strong> {movement} by ${difference:,.2f}.</summary>
          <div class="table-wrap"><table aria-label="Cost breakdown for {escape(change.name)}">
            <thead><tr><th>Period</th><th>Sessions</th><th>Tokens</th><th>Estimated cost</th></tr></thead>
            <tbody>{rows}</tbody>
          </table></div>
        </details>
    """


def _format_dashboard_window_section(
    window: DashboardWindow,
    *,
    is_active: bool,
    scope_key: str,
    scope_label: str,
) -> str:
    delta_pct = "n/a" if window.comparison.total_tokens_delta_pct is None else f"{window.comparison.total_tokens_delta_pct:+.1f}%"
    delta_tone = "var(--warn)" if delta_pct.startswith("+") else "var(--good)"
    headline = f"You spent ${window.summary.estimated_cost_usd:.2f} across {window.summary.requests} requests in {window.label.lower()}."
    if window.key == "all":
        headline = f"You have spent ${window.summary.estimated_cost_usd:.2f} across all recorded {scope_label} usage."
        if scope_label.lower() == "overview":
            headline = f"You have spent ${window.summary.estimated_cost_usd:.2f} across every tool in this dashboard."
    change_text = (
        f"{window.comparison.total_tokens_delta:+,} tokens versus {window.comparison.previous.label}"
        if window.comparison.previous.total_tokens or window.comparison.total_tokens_delta
        else "No comparable previous window yet."
    )
    token_trend_svg = _svg_line_chart(
        [(point.day[5:], float(point.total_tokens)) for point in window.daily_points],
        stroke="#505df0",
        fill="rgba(80, 93, 240, 0.12)",
        value_formatter=lambda value: f"{int(value):,}",
    )
    cost_trend_svg = _svg_line_chart(
        [(point.day[5:], float(point.estimated_cost_usd)) for point in window.daily_points],
        stroke="#d46a26",
        fill="rgba(212, 106, 38, 0.14)",
        value_formatter=lambda value: f"${value:.2f}",
    )
    requests_trend_svg = _svg_line_chart(
        [(point.day[5:], float(point.requests)) for point in window.daily_points],
        stroke="#9357da",
        fill="rgba(124, 58, 237, 0.12)",
        value_formatter=lambda value: f"{int(value):,}",
    )
    request_cost_svg = _svg_line_chart(
        [
            (point.day[5:], point.estimated_cost_usd / point.requests if point.requests else 0.0)
            for point in window.daily_points
        ],
        stroke="#c54183",
        fill="rgba(190, 24, 93, 0.12)",
        value_formatter=lambda value: f"${value:.3f}",
    )
    projects_svg = _svg_treemap(
        [(entry.name, float(entry.total_tokens)) for entry in window.projects[:10]],
        value_formatter=lambda value: f"{int(value):,}",
        empty_label="No project data available for this view.",
    )
    sessions_svg = _svg_bar_chart(
        [(f"{entry.project_name} / {entry.model or 'unknown'}", float(entry.total_tokens)) for entry in window.top_sessions[:6]],
        bar_color="#d46a26",
        value_formatter=lambda value: f"{int(value):,}",
        empty_label="No top session data available for this view.",
    )
    session_scatter_svg = _svg_scatter(
        [
            (
                f"{entry.project_name} / {entry.model or 'unknown'}",
                float(entry.total_tokens),
                float(entry.estimated_cost_usd),
                float(entry.requests),
            )
            for entry in window.top_sessions[:18]
        ],
        x_formatter=lambda value: f"{int(value):,}",
        y_formatter=lambda value: f"${value:.2f}",
        empty_label="Sessions need tokens, cost, and requests recorded before they can be plotted.",
    )
    calendar_svg = _svg_calendar_heatmap([(point.day, float(point.total_tokens)) for point in window.daily_points])
    heatmap_svg = _svg_heatmap_chart(window.activity_heatmap)
    tool_trend_html = _format_tool_trend(window)
    tool_spend_html = _format_tool_spend_trend(window)
    project_rows = "".join(
        f"""
        <tr>
          <td>{escape(entry.name)}</td>
          <td>{entry.sessions}</td>
          <td>{entry.requests}</td>
          <td>{entry.total_tokens:,}</td>
          <td>${entry.estimated_cost_usd:.2f}</td>
        </tr>
        """
        for entry in window.projects
    ) or '<tr><td colspan="5">No data</td></tr>'
    top_rows = "".join(
        f"""
        <tr>
          <td>{escape(entry.project_name)}</td>
          <td>{escape(entry.model or 'unknown')}</td>
          <td>{entry.requests}</td>
          <td>{entry.total_tokens:,}</td>
          <td>${entry.estimated_cost_usd:.2f}</td>
        </tr>
        """
        for entry in window.top_sessions
    ) or '<tr><td colspan="5">No data</td></tr>'
    history_rows = "".join(
        f"""
        <tr>
          <td>{escape(_fmt_short_dt(entry.updated_at))}</td>
          <td>{escape(entry.project_name)}</td>
          <td>{escape(entry.model or 'unknown')}</td>
          <td>{entry.requests}</td>
          <td>{entry.total_tokens:,}</td>
          <td>${entry.estimated_cost_usd:.2f}</td>
        </tr>
        """
        for entry in window.history
    ) or '<tr><td colspan="6">No data</td></tr>'
    anomalies_html = "".join(f"<li>{escape(item)}</li>" for item in window.insights.anomalies) or "<li>none</li>"
    recommendations_html = "".join(f"<li>{escape(item)}</li>" for item in window.insights.recommendations) or "<li>none</li>"
    project_drilldown_html = _format_project_drilldown(window, scope_key)
    tool_share_html = _format_tool_share(window)
    badges_html = "".join(
        f'<div class="summary-badge"><strong>{escape(badge.label)}:</strong>{escape(badge.value)}</div>'
        for badge in window.badges
    )
    expensive_session_html = ""
    if window.expensive_session:
        expensive_session_html = f"""
          <div class="spotlight-card">
            <div>
              <h3>Most Expensive Session</h3>
              <p>{escape(window.expensive_session.project_name)} used {escape(window.expensive_session.model or 'unknown')} and drove the highest estimated cost in this view.</p>
            </div>
            <div class="spotlight-kpis">
              <div class="spotlight-kpi"><strong>${window.expensive_session.estimated_cost_usd:.2f}</strong><span>Estimated cost</span></div>
              <div class="spotlight-kpi"><strong>{window.expensive_session.total_tokens:,}</strong><span>Tokens</span></div>
              <div class="spotlight-kpi"><strong>{window.expensive_session.requests}</strong><span>Requests</span></div>
            </div>
          </div>
        """
    compare = comparison(window)
    if compare:
        compare = f'<details class="advanced"><summary>Compare projects</summary>{compare}</details>'
    summary_body = overview(window, _changes(window)) + compare
    empty = " is-empty" if not window.summary.sessions else ""
    no_prior = " no-prior" if window.key == "all" or not window.comparison.previous.sessions else ""
    return f"""
    <section class="window{' is-active' if is_active else ''}" data-window="{escape(window.key)}" data-scope="{escape(scope_key)}">
      <div class="grid{empty}{no_prior}">
        <section class="panel usage-summary">
          <h2 class="sr-only">{escape(scope_label)} · {escape(window.label)}</h2>
          {summary_body}
        </section>
        <details class="panel hero-panel" data-view="stats">
          <summary>Session and usage statistics</summary>
          <p class="section-kicker">Start Here</p>
          <div class="window-title">
            <div>
              <h2>{escape(window.label)}</h2>
              <p>{escape(window.description)}</p>
            </div>
            <div class="delta-badge" style="color: {delta_tone};">{escape(window.comparison_label)}: {escape(delta_pct)}</div>
          </div>
          <div class="headline-band">
            <strong>{escape(headline)}</strong>
            <span>{escape(change_text)}</span>
          </div>
          <div class="badge-row">{badges_html}</div>
          {expensive_session_html}
          <div class="metric-grid">
            <div class="metric">
              <span class="label">Total Tokens</span>
              <strong class="value">{window.summary.total_tokens:,}</strong>
              <span class="hint">{window.summary.requests} requests across {window.summary.sessions} sessions</span>
            </div>
            <div class="metric">
              <span class="label">Estimated Cost</span>
              <strong class="value">${window.summary.estimated_cost_usd:.2f}</strong>
              <span class="hint">30 active days ${window.costs.projected_monthly_cost_usd:.2f}</span>
              <span class="hint">{_format_cost_basis_hint(window.summary)}</span>
            </div>
            <div class="metric">
              <span class="label">Avg per Request</span>
              <strong class="value">{window.summary.average_tokens_per_request:,.0f}</strong>
              <span class="hint">Largest session {window.summary.largest_session_tokens:,} tokens</span>
            </div>
            <div class="metric">
              <span class="label">Cache Ratio</span>
              <strong class="value">{escape(_fmt_percent(window.summary.cache_ratio))}</strong>
            </div>
          </div>
        </details>

        {_format_visual_summary(window)}

        <section class="panel period-comparison" data-view="stats">
          <div class="section-header">
            <div>
              <p class="section-kicker">Biggest Change</p>
              <h2>Comparison</h2>
            </div>
          </div>
          <div class="kpi-grid">
            <div class="kpi"><strong>{window.comparison.previous.total_tokens:,}</strong><span>{escape(window.comparison.previous.label)}</span></div>
            <div class="kpi"><strong>{window.comparison.requests_delta:+d}</strong><span>Request delta</span></div>
          </div>
        </section>
        {tool_share_html}

        <section class="panel" data-view="visual">
          <div class="section-header">
            <div>
              <p class="section-kicker">When You Work</p>
              <h2>Work Rhythm</h2>
            </div>
          </div>
          {_format_work_rhythm_card(window)}
        </section>

        <section class="panel" data-view="stats">
          <div class="section-header">
            <div>
              <p class="section-kicker">What Changed</p>
              <h2>Key Takeaways</h2>
            </div>
          </div>
          <ul class="takeaway-list">{''.join(f"<li>{escape(item)}</li>" for item in window.takeaways)}</ul>
        </section>

        <section class="panel" data-view="stats">
          <div class="section-header">
            <div>
              <p class="section-kicker">Work Shape</p>
              <h2>Work Patterns</h2>
            </div>
          </div>
          <div class="kpi-grid">
            <div class="kpi"><strong>{_fmt_minutes(window.summary.median_session_duration_minutes)}</strong><span>Median session length</span></div>
            <div class="kpi"><strong>{window.summary.tokens_per_minute:,.0f}</strong><span>Tokens per minute</span></div>
            <div class="kpi"><strong>{window.summary.median_tokens_per_session:,.0f}</strong><span>Median tokens per session</span></div>
            <div class="kpi"><strong>{window.summary.median_requests_per_session:,.1f}</strong><span>Median requests per session</span></div>
            <div class="kpi"><strong>{escape(_fmt_percent(window.summary.project_concentration_top1_pct))}</strong><span>Top project concentration</span></div>
            <div class="kpi"><strong>{escape(_fmt_percent(window.summary.project_concentration_top3_pct))}</strong><span>Top 3 project concentration</span></div>
            <div class="kpi"><strong>{escape(_fmt_percent(window.summary.model_switching_rate))}</strong><span>Model switching rate</span></div>
            <div class="kpi"><strong>{escape(_fmt_percent(window.summary.reasoning_ratio))}</strong><span>Reasoning share</span>{_format_reasoning_hint(window.summary)}</div>
          </div>
        </section>

        {_format_efficiency_panel(window)}

        {_format_behavior_panel(window)}

        {_format_capabilities_panel(window)}

        {_format_outcomes_panel(window)}

        {_format_context_panel(window)}

        {_format_waste_panel(window)}

        {_render_leaks_panel(window)}

        {_render_runway_panel(window)}

        {_render_efficiency_trend_panel(window)}

{_format_branch_panel(window)}

        {_format_provider_panel(window)}

        <section class="panel" data-view="visual">
          <div class="section-header">
            <div>
              <p class="section-kicker">Why It Happened</p>
              <h2>Charts</h2>
            </div>
          </div>
          <div class="chart-grid">
            <div class="chart-card">
              <h3>Token Trend</h3>
              {token_trend_svg}
            </div>
            <div class="chart-card">
              <h3>Cost Trend</h3>
              {cost_trend_svg}
            </div>
            <div class="chart-card">
              <h3>Requests Trend</h3>
              {requests_trend_svg}
            </div>
            <div class="chart-card">
              <h3>Cost per Request</h3>
              {request_cost_svg}
            </div>
            <div class="chart-card">
              <h3>Project Share</h3>
              {projects_svg}
            </div>
            <div class="chart-card">
              <h3>Top Sessions by Tokens</h3>
              {sessions_svg}
            </div>
            <div class="chart-card">
              <h3>Session Cost vs Tokens</h3>
              {session_scatter_svg}
            </div>
            {tool_trend_html}
            {tool_spend_html}
            <div class="chart-card chart-wide">
              <h3>Activity Calendar</h3>
              {calendar_svg}
              <div class="chart-empty">Daily tokens across the recent history this window can see.</div>
            </div>
            <div class="chart-card chart-wide">
              <h3>Activity Heatmap</h3>
              {heatmap_svg}
              <div class="chart-empty">Hours are shown in local time.</div>
            </div>
          </div>
        </section>

        <section class="panel" data-view="stats">
          <div class="section-header">
            <div>
              <p class="section-kicker">What To Look At</p>
              <h2>Costs and Insights</h2>
            </div>
          </div>
          <div class="split">
            <div class="kpi-grid">
              <div class="kpi"><strong>${window.comparison.current.estimated_cost_usd:.2f}</strong><span>{escape(window.comparison.current.label)}</span></div>
              <div class="kpi"><strong>${window.comparison.previous.estimated_cost_usd:.2f}</strong><span>{escape(window.comparison.previous.label)}</span></div>
              <div class="kpi"><strong>${window.comparison.cost_delta_usd:+.2f}</strong><span>Window delta</span></div>
            </div>
            <div class="split">
              <div class="metric">
                <span class="label">Anomalies</span>
                <ul>{anomalies_html}</ul>
              </div>
              <div class="metric">
                <span class="label">Recommended Actions</span>
                <ul>{recommendations_html}</ul>
                <span class="hint">Possible savings ${window.insights.possible_savings_usd:.2f}</span>
              </div>
            </div>
          </div>
        </section>

        <section class="panel project-lookup" data-view="stats">
          <div class="section-header">
            <div>
              <p class="section-kicker">Go Deeper</p>
              <h2>Project Drilldown</h2>
            </div>
          </div>
          {project_drilldown_html}
        </section>

        <section class="panel session-lookup" data-view="stats">
          <div class="section-header">
            <div>
              <p class="section-kicker">Details</p>
              <h2>Projects, Sessions, and History</h2>
            </div>
            <button class="detail-toggle" type="button" data-toggle-details="details-{escape(scope_key)}-{escape(window.key)}" aria-expanded="true">Hide details</button>
          </div>
          <div class="detail-section" id="details-{escape(scope_key)}-{escape(window.key)}">
            <div class="split">
              <div>
                <div class="section-header">
                  <h3>Top Projects</h3>
                </div>
                <div class="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Project</th>
                        <th>Sessions</th>
                        <th>Requests</th>
                        <th>Tokens</th>
                        <th>Cost</th>
                      </tr>
                    </thead>
                    <tbody>{project_rows}</tbody>
                  </table>
                </div>
              </div>
              <div>
                <div class="section-header">
                  <h3>Top Sessions</h3>
                </div>
                <div class="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Project</th>
                        <th>Model</th>
                        <th>Requests</th>
                        <th>Tokens</th>
                        <th>Cost</th>
                      </tr>
                    </thead>
                    <tbody>{top_rows}</tbody>
                  </table>
                </div>
              </div>
            </div>
            <div class="section-header" style="margin-top: 18px;">
              <h3>Recent Sessions</h3>
            </div>
            <div class="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Updated</th>
                    <th>Project</th>
                    <th>Model</th>
                    <th>Requests</th>
                    <th>Tokens</th>
                    <th>Cost</th>
                  </tr>
                </thead>
                <tbody>{history_rows}</tbody>
              </table>
            </div>
          </div>
        </section>
      </div>
    </section>
    """


def _format_project_drilldown(window: DashboardWindow, scope_key: str) -> str:
    if not window.project_drilldowns:
        return _format_empty_showcase(
            "No project drilldown yet.",
            "Run a few sessions in at least one project and this section will break out project-specific trends, heatmaps, and top sessions.",
        )
    buttons = []
    panels = []
    for index, drilldown in enumerate(window.project_drilldowns):
        project_id = f"{scope_key}-{window.key}-project-{index}"
        buttons.append(
            f'<button class="project-tab-button" type="button" data-project-target="{escape(project_id)}">{escape(drilldown.name)}</button>'
        )
        panels.append(_format_project_panel(project_id, drilldown))
    return (
        '<div class="project-drilldown">'
        f'<div class="project-tab-list">{"".join(buttons)}</div>'
        f'{"".join(panels)}'
        "</div>"
    )


def _format_session_expansion(
    session_id: str,
    sessions: list[SessionDrilldown],
) -> str:
    """The hidden detail row under one top session, opened on click.

    The session's own row carries what the table column already says; this row is
    the rest of the answer — when it ran, which branch, the token split, the tools
    it called, and the files it edited. Sources that record none of those render
    an honest empty set rather than a guessed row, exactly like the panels that
    already follow that rule. The key is the session id alone: a session appears
    once per project table, so it is unique within the table that holds the row.
    """
    match = next((session for session in sessions if session.session_id == session_id), None)
    if match is None:
        return ""
    split = match.token_split
    cells = [
        ("Branch", escape(match.branch or "Not recorded")),
        ("Provider", escape(match.model_provider or "Not recorded")),
        ("Created", escape(_fmt_short_dt(match.created_at))),
        ("Updated", escape(_fmt_short_dt(match.updated_at))),
        ("Requests", str(match.requests)),
        ("Fresh input", f"{split.fresh_input:,}"),
        ("Cached reads", f"{split.cached_read:,}"),
        ("Cache writes", f"{split.cache_write:,}"),
        ("Output", f"{split.output:,}"),
    ]
    if match.compression_ineffective_count:
        cells.append(("Compression misses", str(match.compression_ineffective_count)))
    stat_html = "".join(
        f'<div class="session-stat"><strong>{label}</strong><span>{value}</span></div>'
        for label, value in cells
    )
    tool_rows = "".join(
        f"<tr><td>{escape(tool.name)}</td><td>{tool.calls}</td><td>{tool.errors}</td></tr>"
        for tool in match.tools
    )
    tools_html = ""
    if tool_rows:
        tools_html = (
            '<div class="session-subsection">'
            '<h4>Tools called</h4>'
            '<table><thead><tr><th>Tool</th><th>Calls</th><th>Errors</th></tr></thead>'
            f"<tbody>{tool_rows}</tbody></table></div>"
        )
    edit_rows = "".join(
        f"<tr><td>{escape(edit.path)}</td><td>{escape(edit.action)}</td>"
        f"<td>+{edit.insertions}</td><td>-{edit.deletions}</td></tr>"
        for edit in match.file_edits
    )
    if match.opencode_summary:
        files, additions, deletions, _ = match.opencode_summary
        edit_rows += (
            f"<tr><td>(opencode: {files} file{'s' if files != 1 else ''})</td><td>total</td>"
            f"<td>+{additions}</td><td>-{deletions}</td></tr>"
        )
    edits_html = ""
    if edit_rows:
        edits_html = (
            '<div class="session-subsection">'
            "<h4>Files edited</h4>"
            "<table><thead><tr><th>File</th><th>Action</th><th>Added</th><th>Removed</th></tr></thead>"
            f"<tbody>{edit_rows}</tbody></table></div>"
        )
    return f"""
    <tr class="session-expansion" data-session-expansion="{escape(session_id)}" hidden>
      <td colspan="4">
        <div class="session-detail">
          <div class="session-stats">{stat_html}</div>
          {tools_html}
          {edits_html}
        </div>
      </td>
    </tr>
    """


def _format_project_panel(project_id: str, drilldown: ProjectDrilldown) -> str:
    token_trend_svg = _svg_line_chart(
        [(point.day[5:], float(point.total_tokens)) for point in drilldown.daily_points],
        stroke="#505df0",
        fill="rgba(80, 93, 240, 0.12)",
        value_formatter=lambda value: f"{int(value):,}",
    )
    heatmap_svg = _svg_heatmap_chart(drilldown.activity_heatmap)
    top_rows = "".join(
        f"""
        <tr class="session-row" data-session-id="{escape(entry.session_id)}" tabindex="0" role="button" aria-expanded="false">
          <td>{escape(entry.model or 'unknown')}</td>
          <td>{entry.requests}</td>
          <td>{entry.total_tokens:,}</td>
          <td>${entry.estimated_cost_usd:.2f}</td>
        </tr>
        {_format_session_expansion(entry.session_id, drilldown.sessions)}
        """
        for entry in drilldown.top_sessions
    ) or '<tr><td colspan="4">No data</td></tr>'
    history_rows = "".join(
        f"""
        <tr>
          <td>{escape(_fmt_short_dt(entry.updated_at))}</td>
          <td>{escape(entry.model or 'unknown')}</td>
          <td>{entry.requests}</td>
          <td>{entry.total_tokens:,}</td>
          <td>${entry.estimated_cost_usd:.2f}</td>
        </tr>
        """
        for entry in drilldown.history
    ) or '<tr><td colspan="5">No data</td></tr>'
    file_impact_html = _format_project_file_impact(drilldown.file_impact)
    policy_button = ""
    policy_payload = ""
    if drilldown.policy_markdown and drilldown.policy_filename:
        policy_button = (
            '<button class="action-button" type="button" data-policy-button '
            'title="Downloads a new policy file; existing AGENTS.md/CLAUDE.md is never changed.">'
            "Generate policy file</button>"
        )
        policy_payload = (
            '<script type="application/json" data-policy-json>'
            f"{_json_for_script({'project': drilldown.name, 'filename': drilldown.policy_filename, 'content': drilldown.policy_markdown})}"
            "</script>"
        )
    return f"""
    <div class="project-panel" data-project-panel="{escape(project_id)}">
      <div class="project-meta">
        <div>
          <h3>{escape(drilldown.name)}</h3>
          <p>{escape(drilldown.insights.suggestion)} Possible savings: ${drilldown.insights.possible_savings_usd:.2f}.</p>
        </div>
        <div class="project-actions">
          {policy_button}
          <div class="delta-badge">Top model: {escape(drilldown.summary.top_model or 'unknown')}</div>
        </div>
      </div>
      {policy_payload}
      <div class="metric" style="margin-bottom: 16px;">
        <span class="label">Key Takeaways</span>
        <ul class="takeaway-list">{''.join(f"<li>{escape(item)}</li>" for item in drilldown.takeaways)}</ul>
      </div>
      <div class="project-stats">
        <div class="project-stat"><strong>{drilldown.summary.total_tokens:,}</strong><span>Total tokens</span></div>
        <div class="project-stat"><strong>${drilldown.summary.estimated_cost_usd:.2f}</strong><span>Estimated cost</span></div>
        <div class="project-stat"><strong>{drilldown.summary.requests}</strong><span>Requests</span></div>
        <div class="project-stat"><strong>{escape(_fmt_percent(drilldown.summary.cache_ratio))}</strong><span>Cache ratio</span></div>
      </div>
      <div class="chart-grid">
        <div class="chart-card">
          <h3>Project Token Trend</h3>
          {token_trend_svg}
        </div>
        <div class="chart-card">
          <h3>Project Activity Heatmap</h3>
          {heatmap_svg}
        </div>
      </div>
      <div class="split" style="margin-top: 16px;">
        <div>
          <div class="section-header">
            <h3>Top Sessions in This Project</h3>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Requests</th>
                  <th>Tokens</th>
                  <th>Cost</th>
                </tr>
              </thead>
              <tbody>{top_rows}</tbody>
            </table>
          </div>
        </div>
        <div>
          <div class="section-header">
            <h3>Recent Sessions in This Project</h3>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Updated</th>
                  <th>Model</th>
                  <th>Requests</th>
                  <th>Tokens</th>
                  <th>Cost</th>
                </tr>
              </thead>
              <tbody>{history_rows}</tbody>
            </table>
          </div>
        </div>
      </div>
      {file_impact_html}
    </div>
    """


def _format_project_file_impact(file_impact: list[FileImpactEntry]) -> str:
    if not file_impact:
        return ""
    rows = "".join(
        f"""
        <tr>
          <td>{escape(entry.path)}</td>
          <td>{entry.edits}</td>
          <td>{entry.sessions}</td>
          <td>+{entry.insertions:,}</td>
          <td>-{entry.deletions:,}</td>
        </tr>
        """
        for entry in file_impact
    )
    return f"""
      <div style="margin-top: 16px;">
        <div class="section-header">
          <h3>Most Edited Files in This Project</h3>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>File</th>
                <th>Edits</th>
                <th>Sessions</th>
                <th>Additions</th>
                <th>Deletions</th>
              </tr>
            </thead>
            <tbody>{rows}</tbody>
          </table>
        </div>
      </div>
    """


def _format_work_rhythm_card(window: DashboardWindow) -> str:
    # Peak day and peak hour are deliberately not repeated as meta chips here.
    # The detail sentence above already names both, and the summary badges in
    # "Start Here" carry them too, so a third copy was pure noise.
    return f"""
    <div class="rhythm-card">
      <h3>{escape(window.work_rhythm.headline)}</h3>
      <p>{escape(window.work_rhythm.detail)}</p>
    </div>
    """


def _format_behavior_panel(window: DashboardWindow) -> str:
    behavior = window.behavior
    if behavior is None or not behavior.supported or not behavior.total_calls:
        return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">What the Agent Did</p>
              <h2>Tool Behavior</h2>
            </div>
          </div>
          {_format_empty_showcase("No tool calls recorded for this view.", "This is either a genuinely quiet range, or a scope that does not report tool use. Tool calls are read from Codex rollouts, Claude Code transcripts, the OpenCode part table, the Hermes message log, and DeepSeek Harness event logs; switch to All Time to see which applies.")}
        </section>
        """

    category_svg = _svg_bar_chart(
        [(entry.label, float(entry.calls)) for entry in behavior.categories],
        bar_color="#505df0",
        value_formatter=lambda value: f"{int(value):,}",
        empty_label="No tool categories recorded for this view.",
    )
    tool_svg = _svg_bar_chart(
        [(entry.name, float(entry.calls)) for entry in behavior.tools[:8]],
        bar_color="#9357da",
        value_formatter=lambda value: f"{int(value):,}",
        empty_label="No individual tools recorded for this view.",
    )
    rows = "".join(
        f"""
        <tr>
          <td>{escape(entry.name)}</td>
          <td>{escape(entry.category.title())}</td>
          <td>{entry.calls:,}</td>
          <td>{entry.errors:,}</td>
          <td>{entry.recovered_errors:,}</td>
          <td>{escape(_fmt_percent(entry.error_rate))}</td>
        </tr>
        """
        for entry in behavior.tools[:10]
    )
    return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">What the Agent Did</p>
              <h2>Tool Behavior</h2>
            </div>
            <div class="spotlight-kpis">
              <div class="spotlight-kpi"><strong>{behavior.total_calls:,}</strong><span>Tool calls</span></div>
              <div class="spotlight-kpi"><strong>{escape(_fmt_percent(behavior.error_rate))}</strong><span>Failed</span></div>
              <div class="spotlight-kpi"><strong>{escape(_fmt_percent(behavior.repeat_rate))}</strong><span>Repeated</span></div>
              <div class="spotlight-kpi"><strong>{escape(_fmt_behavior_percent(behavior.repeat_time_rate))}</strong><span>Repeated time</span></div>
              <div class="spotlight-kpi"><strong>{_fmt_behavior_ratio(behavior.read_write_ratio)}</strong><span>Read per edit</span></div>
            </div>
          </div>
          <div class="chart-grid">
            <div class="chart-card" data-view="visual">
              <h3>Calls by Category</h3>
              {category_svg}
            </div>
            <div class="chart-card" data-view="visual">
              <h3>Most Used Tools</h3>
              {tool_svg}
            </div>
            <div class="chart-card" data-view="stats">
              <h3>Failure Detail</h3>
              <div class="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Tool</th>
                      <th>Category</th>
                      <th>Calls</th>
                      <th>Failed</th>
                      <th>Recovered</th>
                      <th>Error rate</th>
                    </tr>
                  </thead>
                  <tbody>{rows}</tbody>
                </table>
              </div>
            </div>
          </div>
          <p class="panel-hint" data-view="stats">{escape(_format_behavior_note(behavior))}</p>
        </section>
        """


def _format_capability_table(title: str, entries, empty: str) -> str:
    if not entries:
        return (
            f'<div class="chart-card"><h3>{escape(title)}</h3>'
            f'<p class="panel-hint">{escape(empty)}</p></div>'
        )
    rows = "".join(
        f"<tr><td>{escape(entry.name)}</td><td>{entry.calls:,}</td>"
        f"<td>{entry.errors:,}</td><td>{entry.sessions:,}</td></tr>"
        for entry in entries[:10]
    )
    return f"""
    <div class="chart-card">
      <h3>{escape(title)}</h3>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Calls</th><th>Failed</th><th>Sessions</th></tr></thead>
          <tbody>{rows}</tbody>
        </table>
      </div>
    </div>
    """


def _format_capabilities_panel(window: DashboardWindow) -> str:
    behavior = window.behavior
    if behavior is None or not (
        behavior.mcp_servers or behavior.skills or behavior.subagent_types
    ):
        return f"""
        <section class="panel" data-view="stats">
          <div class="section-header">
            <div>
              <p class="section-kicker">How Work Was Delegated</p>
              <h2>MCP, Skills &amp; Subagents</h2>
            </div>
          </div>
          {_format_empty_showcase("No MCP, skill, or subagent calls in this view.", "These calls are recognized from MCP tool prefixes, Skill tool arguments, and Agent/Task subagent types. A source that records only shell and file tools legitimately has none.")}
        </section>
        """
    return f"""
        <section class="panel" data-view="stats">
          <div class="section-header">
            <div>
              <p class="section-kicker">How Work Was Delegated</p>
              <h2>MCP, Skills &amp; Subagents</h2>
            </div>
          </div>
          <div class="chart-grid">
            {_format_capability_table("MCP servers", behavior.mcp_servers, "No MCP calls recorded.")}
            {_format_capability_table("Skills", behavior.skills, "No skill calls recorded.")}
            {_format_capability_table("Subagent types", behavior.subagent_types, "No subagent calls recorded.")}
          </div>
          <p class="panel-hint">Calls are attributed by MCP server prefix, Skill name, and Agent/Task subagent type. Sources that do not record the underlying arguments cannot populate these lists.</p>
        </section>
        """


def _format_outcomes_panel(window: DashboardWindow) -> str:
    outcomes = window.outcomes
    if outcomes is None or not outcomes.supported:
        return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">How Sessions Ended</p>
              <h2>Outcomes &amp; Verification</h2>
            </div>
          </div>
          {_format_empty_showcase("No session outcomes for this view.", "Outcomes are classified from ordered tool calls and interrupted turns. A scope with no tool-call data cannot distinguish a completed session from a quiet one.")}
        </section>
        """
    outcome_svg = _svg_donut_chart(
        [
            (label, float(value), VISUAL_PALETTE[index % len(VISUAL_PALETTE)])
            for index, (label, value) in enumerate(outcomes.counts())
        ],
        center_value=f"{outcomes.classified_sessions:,}",
        center_label="classified sessions",
        value_formatter=lambda value: f"{int(value):,}",
        empty_label="No classified outcomes for this view.",
    )
    unclassified = (
        f"<p class=\"panel-hint\">{outcomes.unclassified_sessions:,} sessions had no tool-call signal and were left unclassified.</p>"
        if outcomes.unclassified_sessions
        else ""
    )
    return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">How Sessions Ended</p>
              <h2>Outcomes &amp; Verification</h2>
            </div>
            <div class="spotlight-kpis">
              <div class="spotlight-kpi"><strong>{outcomes.classified_sessions:,}</strong><span>Classified sessions</span></div>
              <div class="spotlight-kpi"><strong>{escape(_fmt_percent(outcomes.verification_rate))}</strong><span>Verified after edit</span></div>
              <div class="spotlight-kpi"><strong>{outcomes.verified_after_edit:,}</strong><span>Verified sessions</span></div>
            </div>
          </div>
          <div class="chart-grid">
            <div class="chart-card" data-view="visual">
              <h3>Outcome Mix</h3>
              {outcome_svg}
            </div>
            <div class="chart-card">
              <h3>Verification</h3>
              <div class="kpi-grid">
                <div class="kpi"><strong>{outcomes.edited_sessions:,}</strong><span>Sessions with edits</span></div>
                <div class="kpi"><strong>{outcomes.verified_after_edit:,}</strong><span>Verify after last edit</span></div>
                <div class="kpi"><strong>{outcomes.pr_created:,}</strong><span>PRs created</span></div>
                <div class="kpi"><strong>{outcomes.unresolved_errors:,}</strong><span>Unresolved errors</span></div>
              </div>
            </div>
          </div>
          {unclassified}
          <p class="panel-hint" data-view="stats">A session is verified only when a successful test, lint, typecheck, or build call lands after its final edit. PR creation is detected from gh/glab create commands.</p>
        </section>
        """


def _format_context_panel(window: DashboardWindow) -> str:
    context = window.context_hygiene
    if context is None or not context.supported:
        return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">Context Pressure</p>
              <h2>Context Hygiene</h2>
            </div>
          </div>
          {_format_empty_showcase("No context measurements for this view.", "Compaction boundaries and peak context are read from Codex token events, Claude Code compact boundaries, and DeepSeek Harness compaction summaries. Sources without either cannot report this panel.")}
        </section>
        """
    peak = f"{context.peak_context_tokens:,}" if context.peak_context_tokens else "n/a"
    first = f"First {context.average_pre_tokens:,.0f}" if context.average_pre_tokens is not None else "First n/a"
    after = f"After {context.average_post_tokens:,.0f}" if context.average_post_tokens is not None else "After n/a"
    compaction_svg = _svg_column_chart(
        [
            ("Before", float(context.average_pre_tokens or 0), VISUAL_PALETTE[1]),
            ("After", float(context.average_post_tokens or 0), VISUAL_PALETTE[0]),
        ],
        value_formatter=lambda value: f"{int(value):,}",
        empty_label="No compaction boundaries recorded to compare before and after.",
    )
    return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">Context Pressure</p>
              <h2>Context Hygiene</h2>
            </div>
            <div class="spotlight-kpis">
              <div class="spotlight-kpi"><strong>{context.compactions:,}</strong><span>Compactions</span></div>
              <div class="spotlight-kpi"><strong>{escape(_fmt_percent(context.compaction_rate))}</strong><span>Sessions compacting</span></div>
              <div class="spotlight-kpi"><strong>{peak}</strong><span>Peak context</span></div>
            </div>
          </div>
          <div class="chart-grid">
            <div class="chart-card">
              <h3>Compaction</h3>
              <div class="kpi-grid">
                <div class="kpi"><strong>{context.sessions_with_compaction:,}</strong><span>Sessions with compaction</span></div>
                <div class="kpi"><strong>{context.compactions:,}</strong><span>Total compactions</span></div>
                <div class="kpi"><strong>{escape(first)}</strong><span>Average before</span></div>
                <div class="kpi"><strong>{escape(after)}</strong><span>Average after</span></div>
              </div>
            </div>
            <div class="chart-card">
              <h3>Re-reads After Compaction</h3>
              <div class="kpi-grid">
                <div class="kpi"><strong>{context.rereads_after_compaction:,}</strong><span>Files re-read</span></div>
                <div class="kpi"><strong>{context.reads:,}</strong><span>Tracked reads</span></div>
                <div class="kpi"><strong>{escape(_fmt_percent(context.reread_rate))}</strong><span>Re-read rate</span></div>
              </div>
            </div>
            <div class="chart-card" data-view="visual">
              <h3>Context Before and After Compaction</h3>
              {compaction_svg}
            </div>
          </div>
          <p class="panel-hint" data-view="stats">A re-read is a file read again after a compaction that had been read before it, with no edit in between. Sandbox recovery and ordinary duplicate reads are not counted here.</p>
        </section>
        """


def _compact_count(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1_000:.0f}k"
    return f"{value:,}"


def _flow_ribbon(
    x1: float,
    top1: float,
    bottom1: float,
    x2: float,
    top2: float,
    bottom2: float,
    *,
    fill: str,
    opacity: float,
    title: str = "",
) -> str:
    middle = (x1 + x2) / 2
    path = (
        f"M {x1:.1f},{top1:.1f} "
        f"C {middle:.1f},{top1:.1f} {middle:.1f},{top2:.1f} {x2:.1f},{top2:.1f} "
        f"L {x2:.1f},{bottom2:.1f} "
        f"C {middle:.1f},{bottom2:.1f} {middle:.1f},{bottom1:.1f} {x1:.1f},{bottom1:.1f} Z"
    )
    title_svg = f"<title>{escape(title)}</title>" if title else ""
    return f'<path class="chart-area" d="{path}" fill="{fill}" fill-opacity="{opacity}">{title_svg}</path>'


def _flow_card(
    x: float,
    y: float,
    width: float,
    height: float,
    *,
    kicker: str,
    amount: str,
    detail: str,
    accent: str,
) -> str:
    if height >= 150:
        kicker_y, amount_y, detail_y, amount_size = y + 26, y + 58, y + 82, 26
    elif height >= 100:
        kicker_y, amount_y, detail_y, amount_size = y + 22, y + 48, y + 68, 22
    elif height >= 78:
        kicker_y, amount_y, detail_y, amount_size = y + 18, y + 42, y + 60, 18
    else:
        kicker_y, amount_y, detail_y, amount_size = y + 16, y + 36, y + 52, 16
    detail_svg = ""
    if detail:
        detail_svg = f'<text x="{x + 16:.1f}" y="{detail_y:.1f}" font-size="9.5" fill="#64718a">{escape(detail)}</text>'
    return (
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{height:.1f}" rx="14" fill="#fffaf2" stroke="rgba(72,53,36,0.16)" />'
        f'<rect x="{x:.1f}" y="{y:.1f}" width="5" height="{height:.1f}" rx="2.5" fill="{accent}" />'
        f'<text x="{x + 16:.1f}" y="{kicker_y:.1f}" font-size="9.5" letter-spacing="1.4" fill="#64718a">{escape(kicker)}</text>'
        f'<text x="{x + 16:.1f}" y="{amount_y:.1f}" font-size="{amount_size}" font-weight="700" fill="#1f1a17">{escape(amount)}</text>'
        f'{detail_svg}'
    )


def _svg_waste_flow(window: DashboardWindow) -> str:
    waste = window.waste
    if waste is None or waste.total_cost_usd <= 0 or waste.waste_cost_usd <= 0:
        return '<div class="waste-flow-empty">No waste to visualize in this view.</div>'
    buckets = {entry.bucket: entry for entry in waste.entries}
    context_entry = buckets.get("cache_miss")
    reread_entry = buckets.get("reread")
    retry_entry = buckets.get("retry")
    abandoned_entry = buckets.get("abandoned")
    dead_entry = buckets.get("dead_subagent")

    context_cost = float(context_entry.cost_usd) if context_entry else 0.0
    reread_cost = float(reread_entry.cost_usd) if reread_entry else 0.0
    failure_cost = float(
        (retry_entry.cost_usd if retry_entry else 0.0)
        + (abandoned_entry.cost_usd if abandoned_entry else 0.0)
        + (dead_entry.cost_usd if dead_entry else 0.0)
    )
    waste_total = float(waste.waste_cost_usd)
    spend_total = float(waste.total_cost_usd)
    useful = max(spend_total - waste_total, 0.0)
    if waste_total <= 0:
        return '<div class="waste-flow-empty">No waste to visualize in this view.</div>'

    flow_top = 50.0
    flow_height = 260.0
    gap = 16.0
    inner_height = flow_height - gap
    if useful <= 0:
        useful_height = 0.0
        waste_height = flow_height
    else:
        waste_height = max(waste_total / spend_total * inner_height, 78.0)
        useful_height = inner_height - waste_height
        if useful_height < 78.0:
            useful_height = 78.0
            waste_height = inner_height - useful_height
    waste_y = flow_top + useful_height + (gap if useful_height else 0.0)
    useful_y = flow_top

    source_x, source_w = 18.0, 154.0
    mid_x, mid_w = 276.0, 176.0
    legend_x, legend_w, legend_h = 560.0, 184.0, 58.0
    legend_gap = 16.0
    legend_start = 86.0

    context_share = context_cost / waste_total if waste_total else 0.0
    reread_share = reread_cost / waste_total if waste_total else 0.0
    failure_share = failure_cost / waste_total if waste_total else 0.0

    ribbons: list[str] = []
    source_right = source_x + source_w
    mid_left = mid_x
    mid_right = mid_x + mid_w
    source_inner = 244.0
    source_top = flow_top + 8.0
    useful_source_h = useful / spend_total * source_inner if spend_total else 0.0
    waste_source_top = source_top + useful_source_h
    if useful > 0:
        ribbons.append(
            _flow_ribbon(
                source_right,
                source_top,
                source_top + useful_source_h,
                mid_left,
                useful_y,
                useful_y + useful_height,
                fill="#505df0",
                opacity=0.18,
                title=f"Useful work: ${useful:,.2f}",
            )
        )
    ribbons.append(
        _flow_ribbon(
            source_right,
            waste_source_top,
            source_top + source_inner,
            mid_left,
            waste_y,
            waste_y + waste_height,
            fill="#d46a26",
            opacity=0.22,
            title=f"Estimated waste: ${waste_total:,.2f}",
        )
    )

    group_labels = {
        "context": "Context tax",
        "reread": "Re-read tax",
        "failure": "Failure tax",
    }
    groups = [
        ("context", context_cost, context_share, "#0c9888"),
        ("reread", reread_cost, reread_share, "#9357da"),
        ("failure", failure_cost, failure_share, "#c54183"),
    ]
    positive_groups = [group for group in groups if group[1] > 0]
    legend_centers = [
        legend_start + index * (legend_h + legend_gap) + legend_h / 2
        for index in range(3)
    ]
    start_positions: dict[str, tuple[float, float]] = {}
    if positive_groups:
        available = max(waste_height - 12.0 - 5.0 * (len(positive_groups) - 1), 6.0 * len(positive_groups))
        heights = [max(2.0, available * group[1] / waste_total) for group in positive_groups]
        scale = available / sum(heights) if sum(heights) > available else 1.0
        heights = [height * scale for height in heights]
        cursor = waste_y + 6.0
        for (key, cost, share, color), height in zip(positive_groups, heights):
            center = cursor + height / 2
            start_positions[key] = (center, height)
            cursor += height + 5.0
    for index, (key, cost, share, color) in enumerate(groups):
        if cost <= 0:
            continue
        start_center, start_height = start_positions[key]
        end_height = max(2.0, min(24.0, share * 24.0))
        end_center = legend_centers[index]
        ribbons.append(
            _flow_ribbon(
                mid_right,
                start_center - start_height / 2,
                start_center + start_height / 2,
                legend_x,
                end_center - end_height / 2,
                end_center + end_height / 2,
                fill=color,
                opacity=0.20,
                title=f"{group_labels[key]}: ${cost:,.2f}",
            )
        )

    cards: list[str] = []
    cards.append(
        _flow_card(
            source_x,
            flow_top,
            source_w,
            flow_height,
            kicker="TOTAL SPEND",
            amount=f"${spend_total:,.2f}",
            detail=f"{window.summary.sessions:,} sessions · {waste_total / spend_total:.0%} waste",
            accent="#4b4036",
        )
    )
    if useful > 0:
        cards.append(
            _flow_card(
                mid_x,
                useful_y,
                mid_w,
                useful_height,
                kicker="USEFUL WORK",
                amount=f"${useful:,.2f}",
                detail=f"{useful / spend_total:.0%} of spend",
                accent="#505df0",
            )
        )
    cards.append(
        _flow_card(
            mid_x,
            waste_y,
            mid_w,
            waste_height,
            kicker="ESTIMATED WASTE",
            amount=f"${waste_total:,.2f}",
            detail=f"{waste_total / spend_total:.0%} of spend",
            accent="#d46a26",
        )
    )

    context_detail = f"{_compact_count(context_entry.amount if context_entry else 0)} fresh tokens · {context_share:.0%}"
    reread_detail = f"{reread_entry.amount if reread_entry else 0:,} reads · {reread_share:.0%}"
    failure_count = sum(
        entry.amount for entry in (retry_entry, abandoned_entry, dead_entry) if entry is not None
    )
    failure_detail = f"{failure_count:,} calls · {failure_share:.0%}"
    legend_rows = [
        ("Context tax", f"${context_cost:,.2f}", context_detail, "#0c9888", context_cost > 0),
        ("Re-read tax", f"${reread_cost:,.2f}", reread_detail, "#9357da", reread_cost > 0),
        ("Failure tax", f"${failure_cost:,.2f}", failure_detail, "#c54183", failure_cost > 0),
    ]
    legend: list[str] = [
        f'<text x="{legend_x:.1f}" y="70" font-size="9.5" letter-spacing="1.4" fill="#64718a">WASTE TYPES</text>'
    ]
    for index, (label, amount, detail, color, active) in enumerate(legend_rows):
        row_y = legend_start + index * (legend_h + legend_gap)
        center = legend_centers[index]
        end_height = max(2.0, min(24.0, (groups[index][2] if active else 0.0) * 24.0))
        fill = "#fffaf2" if active else "rgba(255,250,242,0.55)"
        text_color = "#1f1a17" if active else "#8a8178"
        accent = color if active else "#d6cec4"
        legend.append(
            f'<rect x="{legend_x:.1f}" y="{row_y:.1f}" width="{legend_w:.1f}" height="{legend_h:.1f}" rx="12" fill="{fill}" stroke="rgba(72,53,36,0.14)" />'
            f'<rect x="{legend_x:.1f}" y="{center - end_height / 2:.1f}" width="5" height="{end_height:.1f}" rx="2.5" fill="{accent}" />'
            f'<text x="{legend_x + 18:.1f}" y="{row_y + 22:.1f}" font-size="12" font-weight="600" fill="{text_color}">{escape(label)}</text>'
            f'<text x="{legend_x + legend_w - 12:.1f}" y="{row_y + 22:.1f}" text-anchor="end" font-size="12" font-weight="700" fill="{text_color}">{escape(amount)}</text>'
            f'<text x="{legend_x + 18:.1f}" y="{row_y + 40:.1f}" font-size="9.5" fill="#64718a">{escape(detail)}</text>'
        )

    width = 760
    height = 360
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="waste-flow" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Context tax flow diagram">'
        f'{"".join(ribbons)}{"".join(cards)}{"".join(legend)}</svg>'
    )


def _format_waste_panel(window: DashboardWindow) -> str:
    waste = window.waste
    if waste is None or waste.total_cost_usd <= 0:
        return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">What Bought Nothing</p>
              <h2>Waste Ledger</h2>
            </div>
          </div>
          {_format_empty_showcase("No priced sessions for this view.", "The ledger needs estimated or recorded session cost. A scope with no priced sessions cannot turn waste counts into dollars.")}
        </section>
        """
    rows = "".join(
        f"<tr><td>{escape(entry.label)}</td><td>{entry.amount:,}</td>"
        f"<td>${entry.cost_usd:,.2f}</td><td>{escape(entry.detail)}</td></tr>"
        for entry in waste.entries
    )
    flow = _svg_waste_flow(window)
    context = window.context_hygiene
    relearn_hint = ""
    if context is not None and context.supported and context.reads > 0:
        relearn_hint = (
            '<p class="panel-hint" data-view="stats">The re-read tax is the direct relearning share. '
            f"Post-compaction re-reads: {context.rereads_after_compaction:,} of "
            f"{context.reads:,} tracked reads ({escape(_fmt_percent(context.reread_rate))}).</p>"
        )
    return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">What Bought Nothing</p>
              <h2>Waste Ledger</h2>
            </div>
            <div class="spotlight-kpis">
              <div class="spotlight-kpi"><strong>${waste.waste_cost_usd:,.2f}</strong><span>Estimated waste</span></div>
              <div class="spotlight-kpi"><strong>{escape(_fmt_percent(waste.waste_rate))}</strong><span>Of spend</span></div>
              <div class="spotlight-kpi"><strong>${waste.total_cost_usd:,.2f}</strong><span>Total spend</span></div>
            </div>
          </div>
          <div class="chart-card chart-wide waste-flow-card" data-view="visual">
            <h3>Context Tax</h3>
            {flow}
          </div>
          {relearn_hint}
          <div class="table-wrap" data-view="stats">
            <table>
              <thead><tr><th>Bucket</th><th>Count / tokens</th><th>Cost</th><th>What it measures</th></tr></thead>
              <tbody>{rows}</tbody>
            </table>
          </div>
          <p class="panel-hint" data-view="stats">Estimates only. Tool-level buckets allocate each session's cost evenly across its calls because the sources bill per session, not per call. Cold-context premium is priced from fresh input tokens against the cached-read rate. Buckets are measured independently and may overlap; the total is capped at spend.</p>
        </section>
        """


def _format_branch_panel(window: DashboardWindow) -> str:
    branches = window.branches
    if branches is None or not branches.supported or not branches.branches:
        return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">Where The Work Went</p>
              <h2>Branches</h2>
            </div>
          </div>
          {_format_empty_showcase("No branch data for this view.", "Branches are read from the Codex session database and from Claude Code transcripts, and from the Hermes database when one was recorded. OpenCode and DeepSeek Harness never record one, and a session started outside a checkout has none, so those sessions never appear here; switch tools or windows to see branch-level spend.")}
        </section>
        """

    idle_names = {branch.label for branch in branches.idle_branches}
    rows = "".join(
        f"""
        <tr class="{'is-idle' if branch.label in idle_names else ''}">
          <td>{escape(branch.name)}<span class="cell-sub">{escape(branch.project_name)}</span></td>
          <td>{branch.sessions}</td>
          <td>{branch.tokens_per_session:,.0f}</td>
          <td>{branch.total_tokens:,}</td>
          <td>${branch.estimated_cost_usd:.2f}</td>
          <td>{escape(_fmt_idle(branch.idle_days))}</td>
        </tr>
        """
        for branch in branches.branches
    )
    idle_kpi = (
        f'<div class="spotlight-kpi"><strong>${branches.idle_cost_usd:.2f}</strong><span>Idle spend</span></div>'
        if branches.idle_branches
        else '<div class="spotlight-kpi"><strong>None</strong><span>Idle spend</span></div>'
    )
    branch_svg = _svg_bar_chart(
        [(branch.name, float(branch.estimated_cost_usd)) for branch in branches.branches[:8]],
        bar_color="#d46a26",
        value_formatter=lambda value: f"${value:.2f}",
        empty_label="No branch spend recorded for this view.",
    )
    return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">Where The Work Went</p>
              <h2>Branches</h2>
            </div>
            <div class="spotlight-kpis">
              <div class="spotlight-kpi"><strong>{len(branches.branches)}</strong><span>Branches</span></div>
              <div class="spotlight-kpi"><strong>{branches.tracked_sessions}</strong><span>Sessions on a branch</span></div>
              <div class="spotlight-kpi"><strong>{len(branches.idle_branches)}</strong><span>Went quiet</span></div>
              {idle_kpi}
            </div>
          </div>
          <div class="chart-card" data-view="visual" style="margin-bottom: 16px;">
            <h3>Spend by Branch</h3>
            {branch_svg}
          </div>
          <div class="table-wrap" data-view="stats">
            <table>
              <thead>
                <tr>
                  <th>Branch</th>
                  <th>Sessions</th>
                  <th>Tokens/session</th>
                  <th>Tokens</th>
                  <th>Cost</th>
                  <th>Last active</th>
                </tr>
              </thead>
              <tbody>{rows}</tbody>
            </table>
          </div>
          <p class="panel-hint" data-view="stats">{escape(_format_branch_note(branches))}</p>
        </section>
        """


def _format_branch_note(branches) -> str:
    tracked = f"{branches.tracked_sessions} of {branches.total_sessions} sessions"
    if branches.untracked_sessions:
        tracked += f", with {branches.untracked_sessions} not recorded on a branch"
    note = f"Ranked by cost across {tracked}."
    if branches.idle_branches:
        worst = branches.idle_branches[0]
        note += (
            f" A branch counts as quiet after {DEFAULT_IDLE_BRANCH_DAYS} days without a session; "
            f"{worst.label} has been quiet for {worst.idle_days} days."
        )
    else:
        note += " No branch has gone quiet in this window."
    return note


def _format_provider_panel(window: DashboardWindow) -> str:
    providers = [entry for entry in window.providers if entry.total_tokens > 0]
    if not providers:
        return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">Who Billed You</p>
              <h2>Providers</h2>
            </div>
          </div>
          {_format_empty_showcase("No provider data for this view.", "Vendors are resolved from the model name each session recorded, so a scope with no sessions has nothing to attribute yet.")}
        </section>
        """

    total_cost = sum(entry.estimated_cost_usd for entry in providers)
    unidentified = [entry for entry in providers if entry.name == UNIDENTIFIED_VENDOR_LABEL]
    cost_svg = _svg_donut_chart(
        [
            (entry.name, float(entry.estimated_cost_usd), VISUAL_PALETTE[index % len(VISUAL_PALETTE)])
            for index, entry in enumerate(providers)
        ],
        center_value=f"${total_cost:,.2f}",
        center_label="estimated spend",
        value_formatter=lambda value: f"${value:,.2f}",
        empty_label="No provider spend recorded for this view.",
    )
    rows = "".join(
        f"""
        <tr>
          <td>{escape(entry.name)}</td>
          <td>{entry.sessions}</td>
          <td>{entry.total_tokens:,}</td>
          <td>${entry.estimated_cost_usd:.2f}</td>
          <td>{escape(_fmt_percent(entry.estimated_cost_usd / total_cost if total_cost else None))}</td>
        </tr>
        """
        for entry in providers
    )
    note = f"Resolved from the model name each session recorded, across {sum(e.sessions for e in providers)} sessions."
    if unidentified:
        note += (
            f" {unidentified[0].sessions} session"
            f"{'s' if unidentified[0].sessions != 1 else ''} ran a model this machine records only "
            "an internal codename for, so no vendor can be attributed and "
            f"{escape(_fmt_percent(unidentified[0].estimated_cost_usd / total_cost if total_cost else None))} "
            "of spend sits unassigned."
        )
    return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">Who Billed You</p>
              <h2>Providers</h2>
            </div>
            <div class="spotlight-kpis">
              <div class="spotlight-kpi"><strong>{len(providers)}</strong><span>Vendors</span></div>
              <div class="spotlight-kpi"><strong>${total_cost:.2f}</strong><span>Total spend</span></div>
            </div>
          </div>
          <div class="chart-grid">
            <div class="chart-card" data-view="visual">
              <h3>Cost Share by Vendor</h3>
              {cost_svg}
            </div>
            <div class="chart-card" data-view="stats">
              <h3>Provider Detail</h3>
              <div class="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Vendor</th>
                      <th>Sessions</th>
                      <th>Tokens</th>
                      <th>Cost</th>
                      <th>Share</th>
                    </tr>
                  </thead>
                  <tbody>{rows}</tbody>
                </table>
              </div>
            </div>
          </div>
          <p class="panel-hint" data-view="stats">{escape(note)}</p>
        </section>
        """


def _format_efficiency_panel(window: DashboardWindow) -> str:
    """What the window's spend bought, measured against the edits it produced.

    The per-line figures are only rendered when a source in scope actually records
    file edits. A tool whose database stores tokens and cost but nothing about
    files gets an explanation instead of a number, because dividing its spend by
    zero lines would rank the least measurable tool as the most expensive one.
    """
    efficiency = window.efficiency
    if efficiency is None:
        return ""
    if not efficiency.tracked:
        named = ", ".join(efficiency.untracked_sources) or "These tools"
        return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">What You Bought</p>
              <h2>Efficiency</h2>
            </div>
          </div>
          {_format_empty_showcase("This view records no file changes.", f"{escape(named)} store tokens and cost but not which files a session edited, so cost per line changed cannot be computed here. Adding Codex, Claude Code, or DeepSeek Harness sessions gives this panel something to measure.")}
        </section>
        """

    if efficiency.lines_changed:
        kpis = f"""
            <div class="kpi"><strong>${efficiency.cost_per_1k_lines:,.2f}</strong><span>Cost per 1k lines changed</span></div>
            <div class="kpi"><strong>${efficiency.cost_per_file:,.2f}</strong><span>Cost per file touched</span></div>
            <div class="kpi"><strong>${efficiency.cost_per_editing_session:,.2f}</strong><span>Cost per editing session</span></div>
            <div class="kpi"><strong>{escape(_fmt_percent(efficiency.read_only_cost_share))}</strong><span>Spend on read-only sessions</span></div>
            <div class="kpi"><strong>{escape(_fmt_percent(efficiency.rework_ratio))}</strong><span>Rework ratio</span></div>
            <div class="kpi"><strong>{efficiency.churn_files:,}</strong><span>Files net shrank</span></div>
        """
    else:
        # Tracked sources ran, but nothing in this window changed a file. The cost
        # figures have no denominator, so showing zeroes would imply free work.
        kpis = f"""
            <div class="kpi"><strong>{efficiency.editing_sessions + efficiency.read_only_sessions:,}</strong><span>Sessions with tracked edits</span></div>
            <div class="kpi"><strong>{efficiency.read_only_sessions:,}</strong><span>Sessions that changed nothing</span></div>
            <div class="kpi"><strong>${efficiency.tracked_cost_usd:,.2f}</strong><span>Spend on tracked tools</span></div>
        """

    note = (
        f"Measured across {efficiency.editing_sessions:,} editing and "
        f"{efficiency.read_only_sessions:,} read-only sessions: "
        f"{efficiency.insertions:,} lines added and {efficiency.deletions:,} removed "
        f"across {efficiency.files_touched:,} files."
    )
    if efficiency.untracked_sources:
        named = " and ".join(efficiency.untracked_sources)
        note += (
            f" {escape(named)} recorded ${efficiency.untracked_cost_usd:,.2f} in this window but "
            "report no file edits, so that spend is excluded from every ratio above "
            "rather than counted as cost with no work to divide by."
        )

    tool_efficiency_svg = _svg_bar_chart(
        [
            (entry.label, float(entry.cost_per_1k_lines))
            for entry in window.tool_efficiency
            if entry.cost_per_1k_lines is not None
        ],
        bar_color="#9357da",
        value_formatter=lambda value: f"${value:,.2f}",
        empty_label="No per-tool cost per line to chart yet.",
    )
    hotspot_svg = _svg_bar_chart(
        [(entry.path, float(entry.edits)) for entry in efficiency.hotspots[:8]],
        bar_color="#d46a26",
        value_formatter=lambda value: f"{int(value):,} edits",
        empty_label="No rewritten files recorded for this view.",
    )
    return f"""
        <section class="panel">
          <div class="section-header">
            <div>
              <p class="section-kicker">What You Bought</p>
              <h2>Efficiency</h2>
            </div>
            <div class="spotlight-kpis">
              <div class="spotlight-kpi"><strong>{efficiency.lines_changed:,}</strong><span>Lines changed</span></div>
              <div class="spotlight-kpi"><strong>{efficiency.files_touched:,}</strong><span>Files touched</span></div>
            </div>
          </div>
          <div class="kpi-grid">{kpis}</div>
          <div class="chart-grid" style="margin-top: 16px;">
            <div class="chart-card" data-view="visual">
              <h3>Cost per 1k Lines by Tool</h3>
              {tool_efficiency_svg}
            </div>
            <div class="chart-card" data-view="visual">
              <h3>Most Rewritten Files</h3>
              {hotspot_svg}
            </div>
          </div>
          {_format_tool_efficiency_table(window.tool_efficiency)}
          {_format_hotspot_table(efficiency.hotspots)}
          <p class="panel-hint" data-view="stats">{escape(note)}</p>
        </section>
        """


def _format_hotspot_table(hotspots: list) -> str:
    """Files the agents kept rewriting, ranked across every project at once.

    Project drilldowns already show file impact one repo at a time. This is the
    cross-project view, which is the only place a file that is hard in three
    different repositories can show up as one problem.
    """
    if not hotspots:
        return ""
    rows = "".join(
        f"""
        <tr>
          <td>{escape(entry.path)}</td>
          <td>{entry.sessions:,}</td>
          <td>{entry.edits:,}</td>
          <td>{entry.insertions:,}</td>
          <td>{entry.deletions:,}</td>
          <td>{entry.net_lines:+,}</td>
        </tr>
        """
        for entry in hotspots
    )
    return f"""
        <div class="chart-card" data-view="stats">
          <h3>Most Rewritten Files</h3>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>File</th>
                  <th>Sessions</th>
                  <th>Edits</th>
                  <th>Added</th>
                  <th>Removed</th>
                  <th>Net</th>
                </tr>
              </thead>
              <tbody>{rows}</tbody>
            </table>
          </div>
        </div>
        """


def _format_tool_efficiency_table(entries: list) -> str:
    """Per-tool cost against per-tool work, on the Overview only.

    This is the comparison a multi-agent user cannot make anywhere else: which
    tool actually produced the work per dollar. Tools that record no file edits
    stay in the table with their spend visible and their ratio marked
    unmeasurable, because hiding them would quietly reduce this to a cost ranking
    of only the tools that happen to be measurable.
    """
    if not entries:
        return ""
    rows = "".join(
        f"""
        <tr>
          <td>{escape(entry.label)}</td>
          <td>{entry.sessions:,}</td>
          <td>${entry.estimated_cost_usd:,.2f}</td>
          <td>{entry.lines_changed:,}</td>
          <td>{entry.files_touched:,}</td>
          <td>{'$' + format(entry.cost_per_1k_lines, ',.2f') if entry.cost_per_1k_lines is not None else 'Not recorded'}</td>
        </tr>
        """
        for entry in entries
    )
    return f"""
        <div class="chart-card" data-view="stats">
          <h3>Cost per 1k Lines by Tool</h3>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Tool</th>
                  <th>Sessions</th>
                  <th>Spend</th>
                  <th>Lines</th>
                  <th>Files</th>
                  <th>Cost / 1k lines</th>
                </tr>
              </thead>
              <tbody>{rows}</tbody>
            </table>
          </div>
        </div>
        """


def _format_reasoning_hint(summary) -> str:
    if not summary.reasoning_output_tokens:
        return '<span class="kpi-hint">Not reported by these tools</span>'
    return f'<span class="kpi-hint">{summary.reasoning_output_tokens:,} tokens, billed as output</span>'


def _fmt_idle(days: int) -> str:
    if days <= 0:
        return "today"
    if days == 1:
        return "1 day ago"
    if days < 30:
        return f"{days} days ago"
    return f"{days // 30} mo ago"


def _format_behavior_note(behavior) -> str:
    sessions_noun = "session" if behavior.sessions_with_calls == 1 else "sessions"
    note = (
        "Categories are normalized across tools, so exec_command, Bash and bash all count "
        f"as Execute. Repeated calls are counted within a single session, across "
        f"{behavior.sessions_with_calls:,} {sessions_noun} with tool use."
    )
    if behavior.abandoned_turns:
        turn_noun = "turn was" if behavior.abandoned_turns == 1 else "turns were"
        note += f" {behavior.abandoned_turns} {turn_noun} abandoned before finishing."
    else:
        note += " Abandoned turns are only recorded where the source reports them (Codex)."
    if behavior.total_duration_ms:
        timed_noun = "call" if behavior.timed_calls == 1 else "calls"
        note += (
            f" Repeated time is the share of tool-call time spent on repeat work, measured over the "
            f"{behavior.timed_calls:,} timed {timed_noun} (OpenCode and Claude record durations; Codex does not)."
        )
    else:
        note += " This scope does not record tool-call durations, so repeated time is unavailable."
    note += " A recovered failure is one that was later retried to success in the same session; "
    note += "recovery is an exact command match, so a retry that changes the command is not counted."
    return note


def _fmt_behavior_percent(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.0f}%"


def _fmt_behavior_ratio(value: float | None) -> str:
    if value is None:
        return "n/a"
    if value >= 10:
        return f"{value:.0f}"
    return f"{value:.1f}"


def _format_empty_showcase(title: str, detail: str) -> str:
    return f"""
    <div class="empty-showcase">
      <strong>{escape(title)}</strong>
      <p>{escape(detail)}</p>
    </div>
    """


def _format_empty_chart(title: str, detail: str) -> str:
    return f'<div class="chart-empty">{_format_empty_showcase(title, detail)}</div>'


VISUAL_PALETTE = ["#505df0", "#d46a26", "#9357da", "#c54183", "#0c9888", "#ca8a04"]


def _format_visual_summary(window: DashboardWindow) -> str:
    """A chart-first read of the window for the Graphs view.

    Everything here already exists as text or tables elsewhere: the token split
    was a hint line under the cost metric, the current-versus-previous figures
    were two bare numbers, and spend share was only a ranked table. The Graphs
    view turns those into pictures, so the numbers that matter are legible at a
    glance instead of being read row by row.
    """
    split = window.summary.token_split()
    token_donut = _svg_donut_chart(
        [
            ("Fresh input", float(split.fresh_input), VISUAL_PALETTE[0]),
            ("Cached read", float(split.cached_read), "#2ea596"),
            ("Cache write", float(split.cache_write), "#8ed3c5"),
            ("Output", float(split.output), VISUAL_PALETTE[1]),
        ],
        center_value=f"{window.summary.total_tokens:,}",
        center_label="total tokens",
        value_formatter=lambda value: f"{int(value):,}",
        empty_label="This view recorded no token split to chart.",
    )

    tools = [entry for entry in (window.tool_breakdown or []) if entry.estimated_cost_usd > 0]
    if len(tools) > 1:
        spend_entries = [(entry.name, float(entry.estimated_cost_usd)) for entry in tools]
        spend_label = "Estimated spend by tool"
    else:
        spend_entries = [(entry.name, float(entry.estimated_cost_usd)) for entry in window.projects[:5]]
        other = window.summary.estimated_cost_usd - sum(value for _, value in spend_entries)
        if len(window.projects) > 5 and other > 0:
            spend_entries.append(("Other projects", other))
        spend_label = "Estimated spend by project"
    spend_donut = _svg_donut_chart(
        [
            (name, value, VISUAL_PALETTE[index % len(VISUAL_PALETTE)])
            for index, (name, value) in enumerate(spend_entries)
        ],
        center_value=f"${sum(value for _, value in spend_entries):,.2f}",
        center_label="estimated spend",
        value_formatter=lambda value: f"${value:,.2f}",
        empty_label="No priced sessions in this view yet.",
    )

    comparison = window.comparison
    token_columns = _svg_column_chart(
        [
            (comparison.current.label, float(comparison.current.total_tokens), VISUAL_PALETTE[0]),
            (comparison.previous.label, float(comparison.previous.total_tokens), "#8ed3c5"),
        ],
        value_formatter=lambda value: f"{int(value):,}",
        empty_label="No previous window to compare tokens against.",
    )
    cost_columns = _svg_column_chart(
        [
            (comparison.current.label, float(comparison.current.estimated_cost_usd), VISUAL_PALETTE[1]),
            (comparison.previous.label, float(comparison.previous.estimated_cost_usd), "#f3c98b"),
        ],
        value_formatter=lambda value: f"${value:,.2f}",
        empty_label="No previous window to compare spend against.",
    )

    gauges: list[tuple[str, float | None, str]] = [
        ("Cache hit", window.summary.cache_ratio, VISUAL_PALETTE[0]),
    ]
    if window.outcomes is not None and window.outcomes.supported:
        gauges.append(("Verified after edit", window.outcomes.verification_rate, VISUAL_PALETTE[2]))
    if window.context_hygiene is not None and window.context_hygiene.supported:
        gauges.append(("Sessions compacting", window.context_hygiene.compaction_rate, VISUAL_PALETTE[1]))
    if window.efficiency is not None and window.efficiency.tracked:
        gauges.append(("Read-only spend", window.efficiency.read_only_cost_share, VISUAL_PALETTE[3]))
    health_gauges = _format_gauge_row(
        gauges,
        empty_label="This view records no cache, verification, compaction, or read-only signal to gauge.",
    )
    if comparison.total_tokens_delta_pct is None:
        comparison_note = "No comparable previous window yet."
    else:
        token_word = "up" if comparison.total_tokens_delta_pct >= 0 else "down"
        spend_word = "up" if comparison.cost_delta_usd >= 0 else "down"
        comparison_note = (
            f"Tokens {token_word} {abs(comparison.total_tokens_delta_pct):.1f}% and spend {spend_word} "
            f"${abs(comparison.cost_delta_usd):,.2f} versus {comparison.previous.label}."
        )

    return f"""
        <section class="panel" data-view="visual">
          <div class="section-header">
            <div>
              <p class="section-kicker">Usage breakdown</p>
              <h2>Visual Summary</h2>
            </div>
          </div>
          <p class="section-note">{escape(comparison_note)}</p>
          <div class="chart-grid">
            <div class="chart-card">
              <h3>Token Mix</h3>
              {token_donut}
            </div>
            <div class="chart-card">
              <h3>{escape(spend_label)}</h3>
              {spend_donut}
            </div>
            <div class="chart-card">
              <h3>Tokens: This Window vs Previous</h3>
              {token_columns}
            </div>
            <div class="chart-card">
              <h3>Spend: This Window vs Previous</h3>
              {cost_columns}
            </div>
            <div class="chart-card chart-wide">
              <h3>Health Signals</h3>
              {health_gauges}
            </div>
          </div>
        </section>
        """


def _format_tool_share(window: DashboardWindow) -> str:
    entries = window.tool_breakdown or []
    if not entries:
        return ""
    total_tokens = sum(entry.total_tokens for entry in entries)
    rows = []
    if total_tokens > 0:
        for index, entry in enumerate(entries):
            share = (entry.total_tokens / total_tokens) * 100 if total_tokens else 0.0
            rows.append(
                f"""
        <div class="tool-share-row">
          <div class="tool-share-head">
            <strong>{escape(entry.name)}</strong>
            <span>{share:.1f}%</span>
          </div>
          <div class="tool-share-bar"><span style="--i:{index}; width: {share:.1f}%"></span></div>
          <div class="tool-share-meta">{entry.sessions} session{'s' if entry.sessions != 1 else ''} · {entry.requests} requests · {entry.total_tokens:,} tokens · ${entry.estimated_cost_usd:.2f}</div>
        </div>
        """
            )
    else:
        rows.append('<div class="chart-empty">No token usage recorded across tools yet.</div>')
    return f"""
        <section class="panel" data-view="visual">
          <div class="section-header">
            <div>
              <p class="section-kicker">Where It Happened</p>
              <h2>Tool Share</h2>
            </div>
          </div>
          <div class="tool-share">{"".join(rows)}</div>
        </section>
        """


def _format_cost_basis_hint(summary) -> str:
    split = summary.token_split()
    parts = [
        f"input {split.fresh_input:,}",
        f"cached {split.cached_read:,}",
    ]
    if split.cache_write:
        parts.append(f"cache writes {split.cache_write:,}")
    parts.append(f"output {split.output:,}")
    hint = "Priced per component: " + ", ".join(parts)
    if summary.unrated_sessions:
        noun = "session" if summary.unrated_sessions == 1 else "sessions"
        hint += f" - {summary.unrated_sessions} {noun} on a fallback rate"
    return hint


def _format_window_copy_summary(window: DashboardWindow, *, scope_label: str = "Codex") -> str:
    lines = [
        f"{scope_label} Stats {window.label}",
        f"Tokens: {window.summary.total_tokens:,}",
        f"Requests: {window.summary.requests}",
        f"Estimated cost: ${window.summary.estimated_cost_usd:.2f}",
        f"Top model: {window.summary.top_model or 'unknown'}",
    ]
    if window.takeaways:
        lines.append("Takeaways:")
        lines.extend(f"- {item}" for item in window.takeaways[:3])
    if window.projects:
        top_project = window.projects[0]
        lines.append(
            f"Top project: {top_project.name} with {top_project.total_tokens:,} tokens across {top_project.requests} requests."
        )
    if window.file_impact:
        top_file = window.file_impact[0]
        lines.append(
            f"Top file: {top_file.path} with {top_file.edits} edits and {top_file.insertions + top_file.deletions:,} lines changed."
        )
    return "\n".join(lines)


def _svg_line_chart(
    points: list[tuple[str, float]],
    *,
    stroke: str,
    fill: str,
    value_formatter,
) -> str:
    if not points:
        return _format_empty_chart("No trend yet.", "Activity on more than one day in this window is what draws the trend line.")
    width = 760
    height = 240
    padding_left = 96
    padding_right = 32
    padding_top = 20
    padding_bottom = 38
    values = [value for _, value in points]
    max_value = max(values) if max(values) > 0 else 1.0
    inner_width = width - padding_left - padding_right
    inner_height = height - padding_top - padding_bottom

    def point_x(index: int) -> float:
        if len(points) == 1:
            return padding_left + inner_width / 2
        return padding_left + (index / (len(points) - 1)) * inner_width

    def point_y(value: float) -> float:
        return padding_top + inner_height - (value / max_value) * inner_height

    line_points = " ".join(f"{point_x(index):.1f},{point_y(value):.1f}" for index, (_, value) in enumerate(points))
    area_points = f"{padding_left:.1f},{padding_top + inner_height:.1f} {line_points} {padding_left + inner_width:.1f},{padding_top + inner_height:.1f}"
    max_labels = 6
    label_indexes = (
        sorted({round(i * (len(points) - 1) / max_labels) for i in range(max_labels + 1)})
        if len(points) > max_labels
        else set(range(len(points)))
    )
    labels = "".join(
        f'<text x="{point_x(index):.1f}" y="{height - 12}" text-anchor="middle" font-size="15" fill="#64718a">{escape(label)}</text>'
        for index, (label, _) in enumerate(points)
        if index in label_indexes
    )
    dot_indexes = set(range(len(points))) if len(points) <= 14 else label_indexes
    dots = "".join(
        f'<circle class="chart-dot{" chart-dot-last" if index == len(points) - 1 else ""}" style="--i:{min(index, 24)}" '
        f'cx="{point_x(index):.1f}" cy="{point_y(value):.1f}" r="4" fill="{stroke}">'
        f"<title>{escape(label)}: {escape(value_formatter(value))}</title></circle>"
        for index, (label, value) in enumerate(points)
        if index in dot_indexes
    )
    grid = "".join(
        f'<line x1="{padding_left}" y1="{padding_top + step * (inner_height / 3):.1f}" x2="{width - padding_right}" y2="{padding_top + step * (inner_height / 3):.1f}" stroke="#dae0ef" stroke-dasharray="4 6" />'
        for step in range(4)
    )
    y_labels = "".join(
        f'<text x="{padding_left - 8}" y="{padding_top + inner_height - step * (inner_height / 3) + 4:.1f}" text-anchor="end" font-size="15" fill="#64718a">{escape(value_formatter((max_value / 3) * step))}</text>'
        for step in range(4)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart-svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Trend chart">'
        f'{grid}'
        f'<polygon class="chart-area" points="{area_points}" fill="{fill}" />'
        f'<polyline class="chart-line" pathLength="1" points="{line_points}" fill="none" stroke="{stroke}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" />'
        f'{dots}{labels}{y_labels}</svg>'
    )


def _fit_label(label: str, max_chars: int) -> str:
    if len(label) <= max_chars:
        return label
    return "…" + label[-(max_chars - 1) :]


def _svg_bar_chart(
    bars: list[tuple[str, float]],
    *,
    bar_color: str,
    value_formatter,
    empty_label: str,
) -> str:
    if not bars:
        return _format_empty_chart("Nothing to rank yet.", empty_label)
    width = 760
    row_height = 34
    padding = 18
    label_width = 170
    bar_max_width = width - (padding * 2) - label_width - 90
    height = padding * 2 + row_height * len(bars)
    max_value = max(value for _, value in bars) if max(value for _, value in bars) > 0 else 1.0
    max_label_chars = max(8, int(label_width / 6.0) - 2)
    rows = []
    for index, (label, value) in enumerate(bars):
        y = padding + index * row_height
        bar_width = (value / max_value) * bar_max_width
        fitted = _fit_label(label, max_label_chars)
        rows.append(
            f'<text x="{padding}" y="{y + 20}" font-size="12" fill="#1f1a17">{escape(fitted)}<title>{escape(label)}</title></text>'
            f'<rect x="{padding + label_width}" y="{y + 6}" width="{bar_max_width:.1f}" height="16" rx="8" fill="rgba(72,53,36,0.08)" />'
            f'<rect class="chart-bar" style="--i:{min(index, 20)}" x="{padding + label_width}" y="{y + 6}" width="{bar_width:.1f}" height="16" rx="8" fill="{bar_color}" />'
            f'<text x="{padding + label_width + bar_max_width + 10}" y="{y + 19}" font-size="12" fill="#64718a">{escape(value_formatter(value))}</text>'
        )
    return f'<svg xmlns="http://www.w3.org/2000/svg" class="chart-svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Bar chart">{"".join(rows)}</svg>'


def _svg_donut_chart(
    segments: list[tuple[str, float, str]],
    *,
    center_value: str,
    center_label: str,
    value_formatter,
    empty_label: str,
) -> str:
    segments = [(label, float(value), color) for label, value, color in segments if value and value > 0]
    if not segments:
        return _format_empty_chart("Nothing to split yet.", empty_label)
    if len(segments) > 7:
        segments = segments[:6] + [("Other", sum(value for _, value, _ in segments[6:]), "#9c948c")]
    width = 720
    height = 280
    cx = 150
    cy = height / 2
    radius = 84
    thickness = 30
    circumference = 2 * math.pi * radius
    total = sum(value for _, value, _ in segments)
    rings = []
    offset = 0.0
    for label, value, color in segments:
        share = value / total
        dash = share * circumference
        rings.append(
            f'<circle class="donut-ring" style="--circ:{circumference:.2f};--offset:{-offset:.2f}" '
            f'cx="{cx}" cy="{cy}" r="{radius}" fill="none" stroke="{color}" '
            f'stroke-width="{thickness}" stroke-dasharray="{dash:.2f} {circumference - dash:.2f}" '
            f'stroke-dashoffset="{-offset:.2f}" transform="rotate(-90 {cx} {cy})">'
            f"<title>{escape(label)}: {escape(value_formatter(value))} ({share:.0%})</title></circle>"
        )
        offset += dash
    center = (
        f'<text x="{cx}" y="{cy - 2}" text-anchor="middle" font-size="21" font-weight="700" fill="#1f1a17">{escape(center_value)}</text>'
        f'<text x="{cx}" y="{cy + 22}" text-anchor="middle" font-size="11" fill="#64718a">{escape(center_label)}</text>'
    )
    legend_x = 300
    line_height = 34
    legend_top = cy - (len(segments) * line_height) / 2
    legend = []
    for index, (label, value, color) in enumerate(segments):
        y = legend_top + index * line_height
        share = value / total
        legend.append(
            f'<rect x="{legend_x}" y="{y - 11:.1f}" width="14" height="14" rx="4" fill="{color}" />'
            f'<text x="{legend_x + 24}" y="{y + 1:.1f}" font-size="13" font-weight="600" fill="#1f1a17">'
            f"{escape(_fit_label(label, 34))}</text>"
            f'<text x="{width - 24}" y="{y + 1:.1f}" text-anchor="end" font-size="13" fill="#64718a">'
            f"{escape(value_formatter(value))} · {share:.0%}</text>"
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart-svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="Donut chart">'
        f'{"".join(rings)}{center}{"".join(legend)}</svg>'
    )


def _svg_column_chart(
    bars: list[tuple[str, float, str]],
    *,
    value_formatter,
    empty_label: str,
) -> str:
    bars = [(label, float(value), color) for label, value, color in bars if value and value > 0]
    if not bars:
        return _format_empty_chart("Nothing to compare yet.", empty_label)
    width = 720
    height = 250
    padding_left = 64
    padding_right = 20
    padding_top = 34
    padding_bottom = 42
    inner_width = width - padding_left - padding_right
    inner_height = height - padding_top - padding_bottom
    max_value = max(value for _, value, _ in bars)
    slot = inner_width / len(bars)
    bar_width = max(24.0, min(slot * 0.46, 120.0))
    columns = []
    for index, (label, value, color) in enumerate(bars):
        center = padding_left + slot * index + slot / 2
        bar_height = (value / max_value) * inner_height if max_value else 0.0
        top = padding_top + inner_height - bar_height
        columns.append(
            f'<rect class="chart-column" style="--i:{index}" x="{center - bar_width / 2:.1f}" y="{top:.1f}" width="{bar_width:.1f}" '
            f'height="{max(0.0, bar_height):.1f}" rx="8" fill="{color}">'
            f"<title>{escape(label)}: {escape(value_formatter(value))}</title></rect>"
            f'<text x="{center:.1f}" y="{top - 10:.1f}" text-anchor="middle" font-size="12" '
            f'font-weight="600" fill="#1f1a17">{escape(value_formatter(value))}</text>'
            f'<text x="{center:.1f}" y="{height - 14}" text-anchor="middle" font-size="12" fill="#64718a">{escape(label)}</text>'
        )
    grid = "".join(
        f'<line x1="{padding_left}" y1="{padding_top + step * (inner_height / 3):.1f}" '
        f'x2="{width - padding_right}" y2="{padding_top + step * (inner_height / 3):.1f}" '
        f'stroke="rgba(72,53,36,0.12)" stroke-dasharray="4 6" />'
        for step in range(4)
    )
    y_labels = "".join(
        f'<text x="{padding_left - 8}" y="{padding_top + inner_height - step * (inner_height / 3) + 4:.1f}" '
        f'text-anchor="end" font-size="11" fill="#64718a">{escape(value_formatter((max_value / 3) * step))}</text>'
        for step in range(4)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart-svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="Column chart">'
        f'{grid}{y_labels}{"".join(columns)}</svg>'
    )


def _arc_path(cx: float, cy: float, radius: float, start_deg: float, end_deg: float) -> str:
    start = math.radians(start_deg)
    end = math.radians(end_deg)
    x1 = cx + radius * math.cos(start)
    y1 = cy + radius * math.sin(start)
    x2 = cx + radius * math.cos(end)
    y2 = cy + radius * math.sin(end)
    large_arc = 1 if abs(end_deg - start_deg) > 180 else 0
    sweep = 1 if end_deg >= start_deg else 0
    return f"M {x1:.1f} {y1:.1f} A {radius} {radius} 0 {large_arc} {sweep} {x2:.1f} {y2:.1f}"


def _svg_gauge(
    value: float | None,
    *,
    label: str,
    accent: str,
    detail: str = "",
) -> str:
    width = 240
    height = 190
    cx = width / 2
    cy = 128
    radius = 74
    thickness = 20
    start = 150
    sweep = 240
    ratio = 0.0 if value is None else max(0.0, min(1.0, value))
    background = _arc_path(cx, cy, radius, start, start + sweep)
    foreground = _arc_path(cx, cy, radius, start, start + sweep * ratio) if ratio > 0 else ""
    percent = "n/a" if value is None else f"{ratio:.0%}"
    detail_svg = (
        f'<text x="{cx}" y="{cy + 46}" text-anchor="middle" font-size="11" fill="#64718a">{escape(detail)}</text>'
        if detail
        else ""
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="gauge-svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(label)} gauge">'
        f'<path d="{background}" fill="none" stroke="rgba(72,53,36,0.12)" stroke-width="{thickness}" stroke-linecap="round" />'
        f'<path class="gauge-value" pathLength="1" d="{foreground}" fill="none" stroke="{accent}" stroke-width="{thickness}" stroke-linecap="round" />'
        f'<text x="{cx}" y="{cy + 4}" text-anchor="middle" font-size="30" font-weight="700" fill="#1f1a17">{percent}</text>'
        f'<text x="{cx}" y="{cy + 26}" text-anchor="middle" font-size="12" fill="#64718a">{escape(label)}</text>'
        f'{detail_svg}</svg>'
    )


def _format_gauge_row(gauges: list[tuple[str, float | None, str]], *, empty_label: str) -> str:
    usable = [gauge for gauge in gauges if gauge[1] is not None]
    if not usable:
        return _format_empty_chart("No health signal yet.", empty_label)
    cells = "".join(_svg_gauge(value, label=label, accent=accent) for label, value, accent in usable)
    return f'<div class="gauge-row">{cells}</div>'


def _treemap_place(
    areas: list[float],
    indices: list[int],
    x: float,
    y: float,
    width: float,
    height: float,
    placed: list[tuple[int, float, float, float, float]],
) -> None:
    if not indices:
        return
    if len(indices) == 1 or width <= 0 or height <= 0:
        for index in indices:
            placed.append((index, x, y, width, height))
        return
    total = sum(areas[index] for index in indices)
    if total <= 0:
        return
    half = total / 2
    running = 0.0
    split = len(indices)
    for position, index in enumerate(indices):
        running += areas[index]
        if running >= half and position < len(indices) - 1:
            split = position + 1
            break
    left = indices[:split]
    right = indices[split:]
    if not right:
        for index in indices:
            placed.append((index, x, y, width, height))
        return
    left_area = sum(areas[index] for index in left)
    fraction = left_area / total
    if width >= height:
        _treemap_place(areas, left, x, y, width * fraction, height, placed)
        _treemap_place(areas, right, x + width * fraction, y, width * (1 - fraction), height, placed)
    else:
        _treemap_place(areas, left, x, y, width, height * fraction, placed)
        _treemap_place(areas, right, x, y + height * fraction, width, height * (1 - fraction), placed)


def _svg_treemap(
    items: list[tuple[str, float]],
    *,
    value_formatter,
    empty_label: str,
) -> str:
    items = [(label, float(value)) for label, value in items if value and value > 0]
    if not items:
        return _format_empty_chart("Nothing to map yet.", empty_label)
    items.sort(key=lambda item: item[1], reverse=True)
    width = 720
    height = 300
    gap = 3
    areas = [value for _, value in items]
    placed: list[tuple[int, float, float, float, float]] = []
    _treemap_place(areas, list(range(len(items))), 0.0, 0.0, float(width), float(height), placed)
    cells = []
    for index, x, y, cell_width, cell_height in placed:
        label, value = items[index]
        color = VISUAL_PALETTE[index % len(VISUAL_PALETTE)]
        inner_width = max(0.0, cell_width - gap)
        inner_height = max(0.0, cell_height - gap)
        room = max(6, int(inner_width / 7.4))
        cells.append(
            f'<rect class="chart-tile" style="--i:{index}" x="{x + gap / 2:.1f}" y="{y + gap / 2:.1f}" width="{inner_width:.1f}" '
            f'height="{inner_height:.1f}" rx="6" fill="{color}">'
            f"<title>{escape(label)}: {escape(value_formatter(value))}</title></rect>"
        )
        if inner_width >= 72 and inner_height >= 40:
            cells.append(
                f'<text x="{x + gap / 2 + 10:.1f}" y="{y + gap / 2 + 20:.1f}" font-size="12" '
                f'font-weight="600" fill="#fffaf2">{escape(_fit_label(label, room))}</text>'
            )
        if inner_width >= 72 and inner_height >= 60:
            cells.append(
                f'<text x="{x + gap / 2 + 10:.1f}" y="{y + gap / 2 + 38:.1f}" font-size="11" '
                f'fill="rgba(255,250,242,0.85)">{escape(value_formatter(value))}</text>'
            )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart-svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="Treemap">{"".join(cells)}</svg>'
    )


def _svg_scatter(
    points: list[tuple[str, float, float, float]],
    *,
    x_formatter,
    y_formatter,
    empty_label: str,
) -> str:
    points = [(label, float(x), float(y), float(size)) for label, x, y, size in points if x >= 0 and y >= 0]
    if not points:
        return _format_empty_chart("No sessions to plot yet.", empty_label)
    width = 720
    height = 300
    padding_left = 64
    padding_right = 24
    padding_top = 24
    padding_bottom = 48
    inner_width = width - padding_left - padding_right
    inner_height = height - padding_top - padding_bottom
    log_x = [math.log10(1 + max(0.0, x)) for _, x, _, _ in points]
    max_log_x = max(log_x) or 1.0
    max_x = max(x for _, x, _, _ in points) or 1.0
    max_y = max(y for _, _, y, _ in points) or 1.0
    max_size = max(size for _, _, _, size in points) or 1.0
    marks = []
    for index, ((label, x_value, y_value, size_value), log_value) in enumerate(zip(points, log_x)):
        x = padding_left + (log_value / max_log_x) * inner_width
        y = padding_top + inner_height - (y_value / max_y) * inner_height
        radius = 6 + (size_value / max_size) * 12
        marks.append(
            f'<circle class="chart-dot" style="--i:{min(index, 20)}" cx="{x:.1f}" cy="{y:.1f}" r="{radius:.1f}" '
            f'fill="{VISUAL_PALETTE[1]}" fill-opacity="0.55" stroke="{VISUAL_PALETTE[1]}" stroke-width="2">'
            f"<title>{escape(label)}: {escape(x_formatter(x_value))} tokens · "
            f"{escape(y_formatter(y_value))} · {int(size_value):,} requests</title></circle>"
        )
    grid = "".join(
        f'<line x1="{padding_left}" y1="{padding_top + step * (inner_height / 3):.1f}" '
        f'x2="{width - padding_right}" y2="{padding_top + step * (inner_height / 3):.1f}" '
        f'stroke="rgba(72,53,36,0.12)" stroke-dasharray="4 6" />'
        for step in range(4)
    )
    y_labels = "".join(
        f'<text x="{padding_left - 8}" y="{padding_top + inner_height - step * (inner_height / 3) + 4:.1f}" '
        f'text-anchor="end" font-size="11" fill="#64718a">{escape(y_formatter((max_y / 3) * step))}</text>'
        for step in range(4)
    )
    x_ticks = []
    for exponent in range(1, max(1, math.ceil(math.log10(max_x))) + 1):
        tick = 10**exponent
        if tick > max_x * 1.05:
            break
        tick_x = padding_left + (math.log10(1 + tick) / max_log_x) * inner_width
        x_ticks.append(
            f'<text x="{tick_x:.1f}" y="{height - 24}" text-anchor="middle" font-size="10" fill="#64718a">'
            f"{escape(_compact_count(tick))}</text>"
        )
    x_title = (
        f'<text x="{padding_left + inner_width / 2:.1f}" y="{height - 8}" text-anchor="middle" '
        f'font-size="11" fill="#64718a">Tokens per session (log scale)</text>'
    )
    y_title = (
        f'<text x="14" y="{padding_top + inner_height / 2:.1f}" text-anchor="middle" '
        f'font-size="11" fill="#64718a" transform="rotate(-90 14 {padding_top + inner_height / 2:.1f})">Cost per session</text>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart-svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="Bubble chart">'
        f'{grid}{y_labels}{"".join(x_ticks)}{x_title}{y_title}{"".join(marks)}</svg>'
    )


def _svg_calendar_heatmap(points: list[tuple[str, float]]) -> str:
    points = [(day, float(value)) for day, value in points][-91:]
    if not points:
        return _format_empty_chart("No daily activity yet.", "This calendar fills in once sessions land on at least one day.")
    first_day = date.fromisoformat(points[0][0])
    offset = first_day.weekday()
    weeks = max(1, (offset + len(points) + 6) // 7)
    width = 760
    left = 44
    right = 20
    top = 26
    bottom = 22
    gap = 4
    cell = min(34.0, max(12.0, (width - left - right) / weeks - gap))
    height = top + 7 * (cell + gap) + bottom
    max_value = max(value for _, value in points) or 1.0
    lookup = {day: value for day, value in points}
    cells = []
    month_labels = []
    seen_months: set[str] = set()
    for index in range(offset + len(points)):
        weekday = index % 7
        week = index // 7
        x = left + week * (cell + gap)
        y = top + weekday * (cell + gap)
        if index < offset:
            continue
        day_text = points[index - offset][0]
        value = lookup.get(day_text, 0.0)
        day_date = date.fromisoformat(day_text)
        month_key = day_text[:7]
        if month_key not in seen_months and (day_date.day <= 7 or not seen_months):
            seen_months.add(month_key)
            month_labels.append(
                f'<text x="{x:.1f}" y="{top - 8}" font-size="11" fill="#64718a">{day_date.strftime("%b")}</text>'
            )
        cells.append(
            f'<rect class="chart-cell" style="--i:{min(index - offset, 60)}" x="{x:.1f}" y="{y:.1f}" '
            f'width="{cell:.1f}" height="{cell:.1f}" rx="5" '
            f'fill="{_heatmap_color(value / max_value if max_value else 0)}">'
            f"<title>{escape(day_text)}: {int(value):,} tokens</title></rect>"
        )
    weekday_labels = "".join(
        f'<text x="{left - 8}" y="{top + weekday * (cell + gap) + cell / 2 + 4:.1f}" '
        f'text-anchor="end" font-size="11" fill="#64718a">{label}</text>'
        for weekday, label in ((0, "Mon"), (2, "Wed"), (4, "Fri"))
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart-svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="Daily activity calendar">'
        f'{weekday_labels}{"".join(month_labels)}{"".join(cells)}</svg>'
    )


def _svg_stacked_area(
    series: list[tuple[str, list[tuple[str, float]]]],
    *,
    colors: dict[str, str],
    value_formatter,
    empty_label: str,
) -> str:
    if not series or not any(points for _, points in series):
        return _format_empty_chart("Nothing to stack yet.", empty_label)
    width = 760
    height = 280
    padding_left = 58
    padding_right = 20
    padding_top = 26
    padding_bottom = 40
    inner_width = width - padding_left - padding_right
    inner_height = height - padding_top - padding_bottom
    days: list[str] = []
    value_maps: list[tuple[str, dict[str, float]]] = []
    for source, points in series:
        mapping = dict(points)
        value_maps.append((source, mapping))
        for day, _ in points:
            if day not in days:
                days.append(day)
    days.sort()
    if not days:
        return _format_empty_chart("Nothing to stack yet.", empty_label)
    totals: defaultdict[str, float] = defaultdict(float)
    for _, mapping in value_maps:
        for day in days:
            totals[day] += mapping.get(day, 0.0)
    max_total = max(totals.values()) or 1.0
    scale = inner_height / max_total

    def point_x(index: int) -> float:
        if len(days) == 1:
            return padding_left + inner_width / 2
        return padding_left + (index / (len(days) - 1)) * inner_width

    cumulative: defaultdict[str, float] = defaultdict(float)
    areas = []
    for layer, (source, mapping) in enumerate(value_maps):
        top_points = []
        bottom_points = []
        for index, day in enumerate(days):
            value = mapping.get(day, 0.0)
            x = point_x(index)
            y_bottom = padding_top + inner_height - cumulative[day] * scale
            y_top = padding_top + inner_height - (cumulative[day] + value) * scale
            top_points.append(f"{x:.1f},{y_top:.1f}")
            bottom_points.append(f"{x:.1f},{y_bottom:.1f}")
        for day in days:
            cumulative[day] += mapping.get(day, 0.0)
        if any(mapping.get(day, 0.0) > 0 for day in days):
            polygon = " ".join(top_points + list(reversed(bottom_points)))
            areas.append(
                f'<polygon class="chart-area" style="--i:{layer}" points="{polygon}" '
                f'fill="{colors.get(source, "#64718a")}" fill-opacity="0.78">'
                f"<title>{escape(source_label(source))}</title></polygon>"
            )
    grid = "".join(
        f'<line x1="{padding_left}" y1="{padding_top + step * (inner_height / 3):.1f}" '
        f'x2="{width - padding_right}" y2="{padding_top + step * (inner_height / 3):.1f}" '
        f'stroke="rgba(72,53,36,0.12)" stroke-dasharray="4 6" />'
        for step in range(4)
    )
    y_labels = "".join(
        f'<text x="{padding_left - 8}" y="{padding_top + inner_height - step * (inner_height / 3) + 4:.1f}" '
        f'text-anchor="end" font-size="11" fill="#64718a">{escape(value_formatter((max_total / 3) * step))}</text>'
        for step in range(4)
    )
    max_x_labels = 8
    label_indexes = (
        {round(i * (len(days) - 1) / max_x_labels) for i in range(max_x_labels + 1)} if len(days) > 1 else {0}
    )
    x_labels = "".join(
        f'<text x="{point_x(index):.1f}" y="{height - 12}" text-anchor="middle" font-size="11" fill="#64718a">'
        f"{escape(day[5:])}</text>"
        for index, day in enumerate(days)
        if index in label_indexes
    )
    legend = "".join(
        f'<rect x="{48 + legend_index * 150}" y="6" width="12" height="12" rx="3" fill="{colors.get(source, "#64718a")}"/>'
        f'<text x="{66 + legend_index * 150}" y="17" font-size="12" fill="#1f1a17">{escape(source_label(source))}</text>'
        for legend_index, (source, _) in enumerate([entry for entry in series if any(v > 0 for _, v in entry[1])])
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart-svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="Stacked area chart">'
        f'{legend}{grid}{y_labels}{"".join(areas)}{x_labels}</svg>'
    )


def _svg_stacked_bar_chart(
    series: list[tuple[str, list[tuple[str, float]]]],
    *,
    colors: dict[str, str],
    value_formatter,
    empty_label: str,
) -> str:
    if not series or not any(points for _, points in series):
        return _format_empty_chart("Nothing to stack yet.", empty_label)
    width = 760
    height = 260
    padding_left = 58
    padding_right = 20
    padding_top = 26
    padding_bottom = 40
    inner_width = width - padding_left - padding_right
    inner_height = height - padding_top - padding_bottom
    days: list[str] = []
    for _, points in series:
        for day, _ in points:
            if day not in days:
                days.append(day)
    days.sort()
    if not days:
        return _format_empty_chart("Nothing to stack yet.", empty_label)
    day_totals: dict[str, float] = defaultdict(float)
    for _, points in series:
        for day, value in points:
            day_totals[day] += value
    max_total = max(day_totals.values())
    scale = inner_height / max(1.0, max_total)
    slot = inner_width / len(days)
    bar_width = max(4.0, min(slot * 0.72, 26.0))
    stack_heights: dict[str, float] = defaultdict(float)
    bars = []
    for index, day in enumerate(days):
        center = padding_left + slot * index + slot / 2
        for source, points in series:
            value = next((value for point_day, value in points if point_day == day), 0.0)
            if value <= 0:
                continue
            bar_height = value * scale
            y_bottom = padding_top + inner_height - stack_heights[day]
            y_top = y_bottom - bar_height
            bars.append(
                f'<rect class="chart-area" style="--i:{min(index, 24)}" x="{center - bar_width / 2:.1f}" '
                f'y="{y_top:.1f}" width="{bar_width:.1f}" height="{max(0.0, bar_height):.1f}" rx="2" '
                f'fill="{colors.get(source, "#64718a")}"><title>{escape(source)}: {escape(value_formatter(value))} on {escape(day)}</title></rect>'
            )
            stack_heights[day] += bar_height
    grid = "".join(
        f'<line x1="{padding_left}" y1="{padding_top + step * (inner_height / 3):.1f}" x2="{width - padding_right}" y2="{padding_top + step * (inner_height / 3):.1f}" stroke="rgba(72,53,36,0.12)" stroke-dasharray="4 6" />'
        for step in range(4)
    )
    y_labels = "".join(
        f'<text x="{padding_left - 8}" y="{padding_top + inner_height - step * (inner_height / 3) + 4:.1f}" text-anchor="end" font-size="11" fill="#64718a">{escape(value_formatter((max_total / 3) * step))}</text>'
        for step in range(4)
    )
    max_x_labels = 8
    label_indexes = set(round(i * (len(days) - 1) / max_x_labels) for i in range(max_x_labels + 1)) if len(days) > 1 else {0}
    x_labels = "".join(
        f'<text x="{padding_left + slot * index + slot / 2:.1f}" y="{height - 12}" text-anchor="middle" font-size="11" fill="#64718a">{escape(day[5:])}</text>'
        for index, day in enumerate(days)
        if index in label_indexes
    )
    legend = "".join(
        f'<rect x="{48 + legend_index * 150}" y="6" width="12" height="12" rx="3" fill="{colors.get(source, "#64718a")}"/>'
        f'<text x="{66 + legend_index * 150}" y="17" font-size="12" fill="#1f1a17">{escape(source_label(source))}</text>'
        for legend_index, (source, _) in enumerate([entry for entry in series if any(value > 0 for _, value in entry[1])])
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart-svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Stacked bar chart">'
        f'{legend}{grid}{y_labels}{"".join(bars)}{x_labels}</svg>'
    )


def _format_tool_trend(window: DashboardWindow) -> str:
    points = window.tool_daily_points or []
    if not points:
        return ""
    series: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for point in points:
        series[point.source].append((point.day, float(point.total_tokens)))
    ordered = sorted(series.items(), key=lambda item: (-(sum(v for _, v in item[1]) if item[1] else 0), item[0]))
    svg = _svg_stacked_bar_chart(
        ordered,
        colors=SOURCE_CHART_COLORS,
        value_formatter=lambda value: f"{int(value):,}",
        empty_label="Run any tool on more than one day in this window to reveal the stacked trend.",
    )
    return f"""
        <div class="chart-card chart-wide">
          <h3>Tool Trend (Stacked Tokens)</h3>
          {svg}
          <div class="chart-empty">Daily token usage split by tool over the visible window.</div>
        </div>
        """


def _format_tool_spend_trend(window: DashboardWindow) -> str:
    points = window.tool_daily_points or []
    if not points:
        return ""
    series: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for point in points:
        series[point.source].append((point.day, float(point.estimated_cost_usd)))
    ordered = sorted(series.items(), key=lambda item: (-sum(value for _, value in item[1]), item[0]))
    svg = _svg_stacked_area(
        ordered,
        colors=SOURCE_CHART_COLORS,
        value_formatter=lambda value: f"${value:.2f}",
        empty_label="Run any tool on more than one day in this window to reveal spend over time.",
    )
    return f"""
        <div class="chart-card chart-wide">
          <h3>Tool Spend Over Time (Stacked Area)</h3>
          {svg}
          <div class="chart-empty">Estimated cost per day, stacked by tool.</div>
        </div>
        """


def _svg_heatmap_chart(cells: list[HeatmapCell]) -> str:
    if not cells:
        return _format_empty_chart("No activity map yet.", "This heatmap fills in once activity spans different hours of the day.")
    width = 760
    height = 290
    left = 68
    top = 24
    cell_width = 24
    cell_height = 26
    gap = 4
    max_value = max((cell.total_tokens for cell in cells), default=0) or 1
    weekday_labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    lookup = {(cell.weekday, cell.hour): cell for cell in cells}
    rects: list[str] = []
    for weekday in range(7):
        for hour in range(24):
            cell = lookup.get((weekday, hour))
            tokens = cell.total_tokens if cell else 0
            sessions = cell.session_count if cell else 0
            ratio = tokens / max_value if max_value else 0.0
            fill = _heatmap_color(ratio)
            x = left + hour * (cell_width + gap)
            y = top + weekday * (cell_height + gap)
            rects.append(
                f'<rect class="chart-cell" style="--i:{weekday * 24 + hour}" x="{x}" y="{y}" '
                f'width="{cell_width}" height="{cell_height}" rx="7" fill="{fill}">'
                f'<title>{escape(_heatmap_title(weekday_labels[weekday], hour, sessions, tokens))}</title>'
                f"</rect>"
            )
    hour_labels = "".join(
        f'<text x="{left + hour * (cell_width + gap) + cell_width / 2:.1f}" y="{top - 8}" text-anchor="middle" font-size="10" fill="#64718a">{hour:02d}</text>'
        for hour in range(24)
    )
    day_labels = "".join(
        f'<text x="{left - 10}" y="{top + weekday * (cell_height + gap) + 17}" text-anchor="end" font-size="12" fill="#64718a">{label}</text>'
        for weekday, label in enumerate(weekday_labels)
    )
    legend_start_x = 520
    legend_y = 252
    legend = "".join(
        f'<rect x="{legend_start_x + index * 34}" y="{legend_y}" width="24" height="14" rx="7" fill="{_heatmap_color(index / 4)}" />'
        for index in range(5)
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart-svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Activity heatmap">'
        f'{hour_labels}{day_labels}{"".join(rects)}'
        f'<text x="{legend_start_x}" y="{legend_y - 8}" font-size="11" fill="#64718a">Lower activity</text>'
        f'{legend}'
        f'<text x="{legend_start_x + (4 * 34) + 24}" y="{legend_y - 8}" text-anchor="end" font-size="11" fill="#64718a">Higher activity</text>'
        f"</svg>"
    )


def _heatmap_color(ratio: float) -> str:
    if ratio <= 0:
        return "#eef1f8"
    if ratio < 0.25:
        return "#d7deff"
    if ratio < 0.5:
        return "#a8b6ff"
    if ratio < 0.75:
        return "#798afa"
    return "#505df0"


def _heatmap_title(day_label: str, hour: int, sessions: int, tokens: int) -> str:
    return f"{day_label} {hour:02d}:00 - {sessions} sessions, {tokens:,} tokens"


def _format_summary_card_svg(report: DashboardWindow, title: str) -> str:
    delta_text = "n/a" if report.comparison.total_tokens_delta_pct is None else f"{report.comparison.total_tokens_delta_pct:+.1f}%"
    anomalies = report.insights.anomalies[:2] or ["No active anomalies"]
    recommendations = report.insights.recommendations[:2] or ["Usage looks healthy."]
    first_action = recommendations[0]
    second_action = recommendations[1] if len(recommendations) > 1 else recommendations[0]
    first_anomaly = anomalies[0]
    second_anomaly = anomalies[1] if len(anomalies) > 1 else anomalies[0]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630" role="img" aria-label="{escape(title)}">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#fbf5ec"/>
      <stop offset="100%" stop-color="#efe2cf"/>
    </linearGradient>
    <linearGradient id="teal" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#115e59"/>
      <stop offset="100%" stop-color="#505df0"/>
    </linearGradient>
    <linearGradient id="amber" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#d46a26"/>
      <stop offset="100%" stop-color="#d97706"/>
    </linearGradient>
  </defs>
  <rect width="1200" height="630" fill="url(#bg)"/>
  <rect x="34" y="28" width="1132" height="574" rx="32" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>

  <circle cx="1056" cy="126" r="118" fill="rgba(15,118,110,0.10)"/>
  <circle cx="1116" cy="206" r="72" fill="rgba(217,119,6,0.10)"/>
  <circle cx="1012" cy="214" r="18" fill="#505df0"/>
  <circle cx="1066" cy="164" r="18" fill="#d97706"/>
  <circle cx="1120" cy="114" r="18" fill="#505df0"/>

  <text x="74" y="86" font-size="18" letter-spacing="3" fill="#505df0">CODEX STATS</text>
  <text x="74" y="150" font-size="60" font-weight="700" fill="#1f1a17">{escape(title)}</text>
  <text x="74" y="194" font-size="24" fill="#64718a">Compact share card for release notes, README embeds, and social posts.</text>

  <rect x="74" y="226" width="336" height="52" rx="26" fill="rgba(15,118,110,0.08)"/>
  <text x="102" y="258" font-size="20" fill="#134e4a">Top model {escape(report.summary.top_model or "unknown")}</text>
  <rect x="426" y="226" width="190" height="52" rx="26" fill="rgba(180,83,9,0.10)"/>
  <text x="454" y="258" font-size="20" fill="#92400e">Trend {escape(delta_text)}</text>
  <rect x="632" y="226" width="214" height="52" rx="26" fill="rgba(66,48,31,0.06)"/>
  <text x="660" y="258" font-size="20" fill="#4b4036">Cache {escape(_fmt_percent(report.summary.cache_ratio))}</text>

  <rect x="74" y="314" width="240" height="120" rx="24" fill="url(#teal)"/>
  <text x="98" y="350" font-size="16" letter-spacing="2" fill="#d7faf5">TOKENS</text>
  <text x="98" y="397" font-size="40" font-weight="700" fill="#ffffff">{report.summary.total_tokens:,}</text>
  <text x="98" y="423" font-size="18" fill="#d7faf5">{report.summary.sessions} sessions</text>

  <rect x="334" y="314" width="220" height="120" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="358" y="350" font-size="16" letter-spacing="2" fill="#64718a">EST. COST</text>
  <text x="358" y="397" font-size="40" font-weight="700" fill="#1f1a17">${report.summary.estimated_cost_usd:.2f}</text>
  <text x="358" y="423" font-size="18" fill="#64718a">Projected ${report.costs.projected_monthly_cost_usd:.2f}</text>

  <rect x="574" y="314" width="220" height="120" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="598" y="350" font-size="16" letter-spacing="2" fill="#64718a">REQUESTS</text>
  <text x="598" y="397" font-size="40" font-weight="700" fill="#1f1a17">{report.summary.requests}</text>
  <text x="598" y="423" font-size="18" fill="#64718a">Largest {report.summary.largest_session_tokens:,}</text>

  <rect x="814" y="314" width="312" height="120" rx="24" fill="url(#amber)"/>
  <text x="838" y="350" font-size="16" letter-spacing="2" fill="#ffedd5">AVG / REQUEST</text>
  <text x="838" y="397" font-size="40" font-weight="700" fill="#ffffff">{report.summary.average_tokens_per_request:,.0f}</text>
  <text x="838" y="423" font-size="18" fill="#ffedd5">{escape(report.insights.suggestion[:34])}</text>

  <rect x="74" y="466" width="492" height="94" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="98" y="500" font-size="18" letter-spacing="2" fill="#8a4b0f">ANOMALIES</text>
  <text x="98" y="530" font-size="20" fill="#8a4b0f">• {escape(first_anomaly)}</text>
  <text x="98" y="556" font-size="20" fill="#8a4b0f">• {escape(second_anomaly)}</text>

  <rect x="592" y="466" width="534" height="94" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="616" y="500" font-size="18" letter-spacing="2" fill="#4b4036">DO NEXT</text>
  <text x="616" y="530" font-size="20" fill="#4b4036">• {escape(first_action)}</text>
  <text x="616" y="556" font-size="20" fill="#4b4036">• {escape(second_action)}</text>

  <text x="1128" y="590" text-anchor="end" font-size="18" fill="#64718a">Generated by codex-stats</text>
</svg>"""


def _format_cost_card_svg(report: DashboardWindow, title: str) -> str:
    if isinstance(report, DashboardWindow):
        return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630" role="img" aria-label="{escape(title)} cost card">
  <rect width="1200" height="630" fill="#f7efe2"/>
  <rect x="40" y="36" width="1120" height="558" rx="32" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="76" y="92" font-size="18" letter-spacing="3" fill="#d46a26">CODEX STATS</text>
  <text x="76" y="150" font-size="56" font-weight="700" fill="#1f1a17">Cost Snapshot</text>
  <text x="76" y="194" font-size="24" fill="#64718a">{escape(title)}</text>

  <rect x="76" y="244" width="254" height="154" rx="28" fill="#d46a26"/>
  <text x="104" y="286" font-size="16" letter-spacing="2" fill="#ffedd5">WINDOW TOTAL</text>
  <text x="104" y="348" font-size="48" font-weight="700" fill="#ffffff">${report.summary.estimated_cost_usd:.2f}</text>
  <text x="104" y="378" font-size="20" fill="#ffedd5">{escape(report.summary.label.title())}</text>

  <rect x="348" y="244" width="254" height="154" rx="28" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="376" y="286" font-size="16" letter-spacing="2" fill="#64718a">CURRENT COMPARE</text>
  <text x="376" y="348" font-size="48" font-weight="700" fill="#1f1a17">${report.comparison.current.estimated_cost_usd:.2f}</text>
  <text x="376" y="378" font-size="20" fill="#64718a">{escape(report.comparison.current.label)}</text>

  <rect x="620" y="244" width="254" height="154" rx="28" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="648" y="286" font-size="16" letter-spacing="2" fill="#64718a">PREVIOUS COMPARE</text>
  <text x="648" y="348" font-size="48" font-weight="700" fill="#1f1a17">${report.comparison.previous.estimated_cost_usd:.2f}</text>
  <text x="648" y="378" font-size="20" fill="#64718a">{escape(report.comparison.previous.label)}</text>

  <rect x="892" y="244" width="236" height="154" rx="28" fill="#115e59"/>
  <text x="920" y="286" font-size="16" letter-spacing="2" fill="#d7faf5">PROJECTED</text>
  <text x="920" y="348" font-size="44" font-weight="700" fill="#ffffff">${report.costs.projected_monthly_cost_usd:.2f}</text>
  <text x="920" y="378" font-size="20" fill="#d7faf5">Monthly run rate</text>

  <rect x="76" y="436" width="1052" height="112" rx="28" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="104" y="474" font-size="18" letter-spacing="2" fill="#64718a">HIGHEST SESSION</text>
  <text x="104" y="522" font-size="38" font-weight="700" fill="#1f1a17">${report.costs.highest_session_cost_usd:.2f}</text>
  <text x="420" y="522" font-size="24" fill="#4b4036">Window delta ${report.comparison.cost_delta_usd:+.2f}  •  Savings ${report.insights.possible_savings_usd:.2f}</text>

  <text x="1128" y="580" text-anchor="end" font-size="18" fill="#64718a">Generated by codex-stats</text>
</svg>"""


def _format_focus_card_svg(report: DashboardWindow, title: str) -> str:
    anomalies = report.insights.anomalies[:3] or ["No active anomalies"]
    recommendations = report.insights.recommendations[:3] or ["Usage looks healthy."]
    anomaly_lines = _svg_bullet_list(anomalies, x=90, y=290, width=400, line_height=26, max_lines=7, fill="#8a4b0f")
    recommendation_lines = _svg_bullet_list(recommendations, x=620, y=290, width=430, line_height=26, max_lines=7, fill="#1f1a17")
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630" role="img" aria-label="{escape(title)} focus card">
  <rect width="1200" height="630" fill="#f2ece3"/>
  <rect x="40" y="36" width="1120" height="558" rx="32" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="76" y="92" font-size="18" letter-spacing="3" fill="#505df0">CODEX STATS</text>
  <text x="76" y="150" font-size="56" font-weight="700" fill="#1f1a17">Focus Card</text>
  <text x="76" y="194" font-size="24" fill="#64718a">{escape(title)}</text>

  <rect x="76" y="216" width="492" height="306" rx="28" fill="rgba(180,83,9,0.08)" stroke="rgba(180,83,9,0.18)"/>
  <text x="90" y="252" font-size="20" letter-spacing="2" fill="#8a4b0f">WHAT LOOKS OFF</text>
  {anomaly_lines}

  <rect x="604" y="216" width="524" height="306" rx="28" fill="rgba(15,118,110,0.08)" stroke="rgba(15,118,110,0.18)"/>
  <text x="620" y="252" font-size="20" letter-spacing="2" fill="#115e59">WHAT TO DO NEXT</text>
  {recommendation_lines}

  <rect x="76" y="540" width="1052" height="40" rx="20" fill="#fffaf2"/>
  <text x="602" y="566" text-anchor="middle" font-size="20" fill="#4b4036">Avg/request {report.summary.average_tokens_per_request:,.0f}  •  Cache ratio {escape(_fmt_percent(report.summary.cache_ratio))}  •  Large sessions {report.insights.large_session_count}</text>
</svg>"""


def _format_heatmap_card_svg(report: DashboardWindow, title: str) -> str:
    chart_svg = _svg_heatmap_chart(report.activity_heatmap)
    subtitle = "Activity by weekday and hour. Darker cells indicate heavier local usage."
    return _wrap_chart_svg(f"{title} Heatmap", subtitle, chart_svg)


def _format_page_card_svg(report: DashboardWindow, title: str) -> str:
    summary = report.summary
    comparison = report.comparison
    delta_text = "n/a" if comparison.total_tokens_delta_pct is None else f"{comparison.total_tokens_delta_pct:+.1f}%"
    if isinstance(report, DashboardWindow):
        takeaways = report.takeaways[:4] or ["Usage looks healthy."]
        badges = report.badges[:4]
        expensive = report.expensive_session
        rhythm = report.work_rhythm
        trend_svg = _svg_line_chart(
            [(point.day[5:], float(point.total_tokens)) for point in report.daily_points],
            stroke="#505df0",
            fill="rgba(80, 93, 240, 0.12)",
            value_formatter=lambda value: f"{int(value):,}",
        )
    else:
        takeaways = report.insights.recommendations[:4] or ["Usage looks healthy."]
        badges = []
        expensive = None
        rhythm = None
        trend_svg = _svg_bar_chart(
            [(entry.name, float(entry.total_tokens)) for entry in report.projects[:5]],
            bar_color="#505df0",
            value_formatter=lambda value: f"{int(value):,}",
            empty_label="No project data available for this view.",
        )
    heatmap_svg = _svg_heatmap_chart(report.activity_heatmap)
    project_rows = report.projects[:4]
    session_rows = report.top_sessions[:4]
    max_project_tokens = max((entry.total_tokens for entry in project_rows), default=1) or 1
    project_rows_svg = "".join(
        f'<text x="92" y="{1152 + index * 54}" font-size="20" fill="#1f1a17">{escape((entry.name[:26] + "...") if len(entry.name) > 29 else entry.name)}</text>'
        f'<rect x="392" y="{1138 + index * 54}" width="288" height="14" rx="7" fill="rgba(72,53,36,0.08)" />'
        f'<rect x="392" y="{1138 + index * 54}" width="{max(8.0, 288 * (entry.total_tokens / max_project_tokens)):.1f}" height="14" rx="7" fill="#505df0" />'
        f'<text x="692" y="{1150 + index * 54}" font-size="18" fill="#4b4036">{entry.total_tokens:,}</text>'
        f'<text x="790" y="{1150 + index * 54}" font-size="18" fill="#4b4036">${entry.estimated_cost_usd:.2f}</text>'
        for index, entry in enumerate(project_rows)
    ) or '<text x="92" y="1152" font-size="20" fill="#64718a">No project breakdown available for this view.</text>'
    session_rows_svg = "".join(
        f'<text x="92" y="{1440 + index * 42}" font-size="20" fill="#1f1a17">{escape(((entry.project_name + " / " + (entry.model or "unknown"))[:31] + "...") if len(entry.project_name + " / " + (entry.model or "unknown")) > 34 else (entry.project_name + " / " + (entry.model or "unknown")))}</text>'
        f'<text x="600" y="{1440 + index * 42}" font-size="18" fill="#4b4036">{entry.requests} req</text>'
        f'<text x="710" y="{1440 + index * 42}" font-size="18" fill="#4b4036">{entry.total_tokens:,}</text>'
        f'<text x="860" y="{1440 + index * 42}" font-size="18" fill="#4b4036">${entry.estimated_cost_usd:.2f}</text>'
        for index, entry in enumerate(session_rows)
    ) or '<text x="92" y="1440" font-size="20" fill="#64718a">No top sessions available for this view.</text>'
    badge_rows = "".join(
        f'<rect x="{76 + index * 260}" y="248" width="236" height="46" rx="23" fill="rgba(255,255,255,0.72)" stroke="rgba(66,48,31,0.10)"/>'
        f'<text x="{94 + index * 260}" y="276" font-size="18" fill="#1f1a17">{escape(badge.label)}: {escape(badge.value)}</text>'
        for index, badge in enumerate(badges)
    )
    takeaway_lines = _svg_bullet_list(takeaways, x=92, y=556, width=460, line_height=28, max_lines=4, fill="#4b4036")
    expensive_block = ""
    if expensive is not None:
        expensive_block = f"""
  <rect x="664" y="492" width="458" height="124" rx="24" fill="rgba(180,83,9,0.08)" stroke="rgba(180,83,9,0.16)"/>
  <text x="692" y="526" font-size="16" letter-spacing="2" fill="#8a4b0f">MOST EXPENSIVE SESSION</text>
  <text x="692" y="556" font-size="24" font-weight="700" fill="#1f1a17">{escape(expensive.project_name)}</text>
  <text x="692" y="582" font-size="18" fill="#4b4036">{escape(expensive.model or "unknown")}  •  {expensive.requests} requests</text>
  <text x="692" y="606" font-size="28" font-weight="700" fill="#8a4b0f">${expensive.estimated_cost_usd:.2f}</text>
  <text x="942" y="606" font-size="18" fill="#4b4036">{expensive.total_tokens:,} tokens</text>
"""
    rhythm_block = ""
    if rhythm is not None:
        rhythm_meta = (rhythm.peak_day or "No peak day") + (f"  •  {rhythm.peak_hour}" if rhythm.peak_hour else "")
        rhythm_block = f"""
  <rect x="664" y="624" width="458" height="78" rx="24" fill="rgba(15,118,110,0.08)" stroke="rgba(15,118,110,0.16)"/>
  <text x="692" y="650" font-size="16" letter-spacing="2" fill="#115e59">WORK RHYTHM</text>
  <text x="692" y="674" font-size="20" font-weight="700" fill="#1f1a17">{escape(rhythm.headline)}</text>
  <text x="692" y="696" font-size="16" fill="#4b4036">{escape(rhythm_meta)}</text>
"""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="2100" viewBox="0 0 1200 2100" role="img" aria-label="{escape(title)} full page card">
  <defs>
    <linearGradient id="page-bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#fbf6ee"/>
      <stop offset="100%" stop-color="#efe1cb"/>
    </linearGradient>
  </defs>
  <rect width="1200" height="2100" fill="url(#page-bg)"/>
  <rect x="36" y="28" width="1128" height="2044" rx="30" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>

  <text x="76" y="92" font-size="18" letter-spacing="3" fill="#505df0">CODEX STATS</text>
  <text x="76" y="156" font-size="56" font-weight="700" fill="#1f1a17">{escape(title)}</text>
  <text x="76" y="198" font-size="24" fill="#64718a">Single-image export of the active dashboard view.</text>

  <rect x="76" y="322" width="236" height="152" rx="24" fill="#115e59"/>
  <text x="102" y="362" font-size="16" letter-spacing="2" fill="#d7faf5">TOKENS</text>
  <text x="102" y="418" font-size="42" font-weight="700" fill="#ffffff">{summary.total_tokens:,}</text>
  <text x="102" y="446" font-size="18" fill="#d7faf5">{summary.requests} requests / {summary.sessions} sessions</text>

  <rect x="328" y="322" width="236" height="152" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="354" y="362" font-size="16" letter-spacing="2" fill="#64718a">EST. COST</text>
  <text x="354" y="418" font-size="42" font-weight="700" fill="#1f1a17">${summary.estimated_cost_usd:.2f}</text>
  <text x="354" y="446" font-size="18" fill="#64718a">Top model {escape(summary.top_model or "unknown")}</text>

  <rect x="580" y="322" width="264" height="152" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="606" y="362" font-size="16" letter-spacing="2" fill="#64718a">WINDOW DELTA</text>
  <text x="606" y="418" font-size="42" font-weight="700" fill="#1f1a17">{escape(delta_text)}</text>
  <text x="606" y="446" font-size="18" fill="#64718a">{comparison.total_tokens_delta:+,} tokens</text>

  <rect x="860" y="322" width="262" height="152" rx="24" fill="#d46a26"/>
  <text x="886" y="362" font-size="16" letter-spacing="2" fill="#ffedd5">CACHE</text>
  <text x="886" y="418" font-size="42" font-weight="700" fill="#ffffff">{escape(_fmt_percent(summary.cache_ratio))}</text>
  <text x="886" y="446" font-size="18" fill="#ffedd5">Avg/request {summary.average_tokens_per_request:,.0f}</text>

  {badge_rows}

  <rect x="76" y="492" width="560" height="210" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="92" y="526" font-size="18" letter-spacing="2" fill="#4b4036">KEY TAKEAWAYS</text>
  {takeaway_lines}

  {expensive_block}
  {rhythm_block}

  <rect x="76" y="716" width="1046" height="352" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="92" y="752" font-size="18" letter-spacing="2" fill="#115e59">TREND</text>
  <g transform="translate(92 778)">{trend_svg}</g>

  <rect x="76" y="1094" width="1046" height="250" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="92" y="1130" font-size="18" letter-spacing="2" fill="#115e59">TOP PROJECTS</text>
  <text x="690" y="1130" font-size="16" letter-spacing="2" fill="#64718a">TOKENS</text>
  <text x="790" y="1130" font-size="16" letter-spacing="2" fill="#64718a">COST</text>
  {project_rows_svg}

  <rect x="76" y="1364" width="1046" height="246" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="92" y="1400" font-size="18" letter-spacing="2" fill="#115e59">TOP SESSIONS</text>
  <text x="600" y="1400" font-size="16" letter-spacing="2" fill="#64718a">REQ</text>
  <text x="710" y="1400" font-size="16" letter-spacing="2" fill="#64718a">TOKENS</text>
  <text x="860" y="1400" font-size="16" letter-spacing="2" fill="#64718a">COST</text>
  {session_rows_svg}

  <rect x="76" y="1630" width="1046" height="430" rx="24" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="92" y="1666" font-size="18" letter-spacing="2" fill="#115e59">ACTIVITY HEATMAP</text>
  <g transform="translate(92 1696)">{heatmap_svg}</g>

  <text x="1124" y="2050" text-anchor="end" font-size="18" fill="#64718a">Generated by codex-stats</text>
</svg>"""


def _format_projects_card_svg(report: DashboardWindow, title: str) -> str:
    project_rows = report.projects[:4]
    if not project_rows:
        return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630" role="img" aria-label="{escape(title)} projects card">
  <rect width="1200" height="630" fill="#f5eee4"/>
  <rect x="40" y="36" width="1120" height="558" rx="32" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="76" y="92" font-size="18" letter-spacing="3" fill="#505df0">CODEX STATS</text>
  <text x="76" y="150" font-size="56" font-weight="700" fill="#1f1a17">Project Snapshot</text>
  <text x="76" y="194" font-size="24" fill="#64718a">{escape(title)}</text>
  <text x="76" y="320" font-size="30" fill="#4b4036">No project breakdown is available for this scoped report.</text>
</svg>"""
    max_tokens = max(entry.total_tokens for entry in project_rows) or 1
    rows = []
    for index, entry in enumerate(project_rows):
        y = 236 + index * 86
        width = 520 * (entry.total_tokens / max_tokens)
        rows.append(
            f'<text x="90" y="{y}" font-size="26" fill="#1f1a17">{escape(entry.name)}</text>'
            f'<rect x="90" y="{y + 18}" width="520" height="18" rx="9" fill="rgba(72,53,36,0.08)" />'
            f'<rect x="90" y="{y + 18}" width="{width:.1f}" height="18" rx="9" fill="#505df0" />'
            f'<text x="636" y="{y + 34}" font-size="22" fill="#4b4036">{entry.total_tokens:,} tokens</text>'
            f'<text x="868" y="{y + 34}" font-size="22" fill="#4b4036">{entry.requests} req</text>'
            f'<text x="1014" y="{y + 34}" font-size="22" fill="#4b4036">${entry.estimated_cost_usd:.2f}</text>'
        )
    top_sessions = report.top_sessions[:2]
    session_lines = "".join(
        f'<text x="700" y="{260 + index * 42}" font-size="24" fill="#4b4036">• {escape(entry.project_name)} / {escape(entry.model or "unknown")}  {entry.total_tokens:,}</text>'
        for index, entry in enumerate(top_sessions)
    ) or '<text x="700" y="260" font-size="24" fill="#4b4036">No top sessions available.</text>'
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630" role="img" aria-label="{escape(title)} projects card">
  <rect width="1200" height="630" fill="#f5eee4"/>
  <rect x="40" y="36" width="1120" height="558" rx="32" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="76" y="92" font-size="18" letter-spacing="3" fill="#505df0">CODEX STATS</text>
  <text x="76" y="150" font-size="56" font-weight="700" fill="#1f1a17">Project Snapshot</text>
  <text x="76" y="194" font-size="24" fill="#64718a">{escape(title)}</text>
  {''.join(rows)}
  <text x="700" y="224" font-size="20" letter-spacing="2" fill="#8a4b0f">TOP SESSIONS</text>
  {session_lines}
  <text x="1128" y="580" text-anchor="end" font-size="18" fill="#64718a">Generated by codex-stats</text>
</svg>"""


def _wrap_chart_svg(title: str, subtitle: str, chart_svg: str) -> str:
    chart_body = chart_svg.strip()
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="720" viewBox="0 0 1200 720" role="img" aria-label="{escape(title)}">
  <rect width="1200" height="720" fill="#f5f7fc"/>
  <rect x="40" y="36" width="1120" height="648" rx="30" fill="#fffaf2" stroke="rgba(66,48,31,0.10)"/>
  <text x="72" y="94" font-size="18" letter-spacing="3" fill="#505df0">CODEX STATS</text>
  <text x="72" y="148" font-size="42" font-weight="700" fill="#1f1a17">{escape(title)}</text>
  <text x="72" y="184" font-size="22" fill="#64718a">{escape(subtitle)}</text>
  <g transform="translate(72 220)">{chart_body}</g>
</svg>"""


def _svg_bullet_list(
    items: list[str],
    *,
    x: int,
    y: int,
    width: int,
    line_height: int,
    max_lines: int,
    fill: str,
) -> str:
    words_per_line = max(width // 13, 12)
    lines_used = 0
    rows: list[str] = []
    for item in items:
        wrapped = textwrap.wrap(item, width=words_per_line) or [item]
        for index, line in enumerate(wrapped):
            if lines_used >= max_lines:
                return "".join(rows)
            truncated = line
            if lines_used == max_lines - 1 and index < len(wrapped) - 1:
                truncated = line.rstrip(". ") + "..."
            current_y = y + lines_used * line_height
            text_x = x if index == 0 else x + 22
            prefix = "• " if index == 0 else ""
            rows.append(f'<text x="{text_x}" y="{current_y}" font-size="22" fill="{fill}">{escape(prefix + truncated)}</text>')
            lines_used += 1
        if lines_used >= max_lines:
            break
    return "".join(rows)


def _fmt_short_dt(value) -> str:
    return value.astimezone().strftime("%Y-%m-%d %H:%M")


def _fmt_minutes(value: float) -> str:
    if value <= 0:
        return "0m"
    hours = int(value // 60)
    minutes = int(round(value % 60))
    if minutes == 60:
        hours += 1
        minutes = 0
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _fmt_percent(value: float | None) -> str:
    if value is None:
        return "unknown"
    return f"{value * 100:.1f}%"


