"""Compact first screen for the offline report."""

import json
from html import escape

from .models import DashboardWindow

ICONS = {
    "Close": "M6 6l12 12M18 6 6 18",
    "Folder": "M2 6a2 2 0 0 1 2-2h5l3 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2zM2 10h20",
    "Search": "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0zm-2 5 6 6",
    "Settings": "M3 7h5m4 0h9M3 17h9m4 0h5M12 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0zm4 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0z",
    "Summary": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    "Graphs": "M3 3v18h18M6 15l5-6 4 3 6-8",
    "Stats": "M3 4h18v16H3zM3 10h18M3 15h18M10 10v10",
    "Canvas": "M3 5h7v6H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 15h7v6H3zM10 8h4M10 18h4M17.5 8v4",
    "Tokens": "M12 2l9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10M7.5 4.5l9 5",
    "Estimated cost": "M12 2v20M17 6H9.5a3.5 3.5 0 0 0 0 7h5a3 3 0 0 1 0 6H6",
    "Sessions": "M2 5h20v14H2zM6 9l3 3-3 3M13 15h4",
    "Requests": "M2 12h5l3-9 4 18 3-9h5",
    "Export": "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
    "Copy": "M8 8h12v13H8zM4 16H3V3h12v1",
    "Wrapped": "M10 4l2.2 6.8L19 13l-6.8 2.2L10 22l-2.2-6.8L1 13l6.8-2.2zM19 2v6m-3-3h6",
    "Bars": "M5 20V10M12 20V4M19 20v-7",
}


def icon(name: str) -> str:
    return (
        '<svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true" fill="none" '
        'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f'<path d="{ICONS[name]}"/></svg>'
    )


def _metrics(window: DashboardWindow) -> str:
    cards = []
    for name, field in (
        ("Tokens", "total_tokens"),
        ("Estimated cost", "estimated_cost_usd"),
        ("Sessions", "sessions"),
        ("Requests", "requests"),
    ):
        value = getattr(window.summary, field)
        previous = getattr(window.comparison.previous, field)
        formatted = f"${value:,.2f}" if name == "Estimated cost" else f"{value:,}"
        if window.key == "all":
            note = "All recorded history"
        elif previous:
            delta = 100 * (value - previous) / previous
            note = f"<b>{delta:+,.1f}%</b> vs {escape(window.comparison.previous.label)}"
        else:
            note = "No previous usage"
        hint = ' title="Recorded costs where available, otherwise estimated from model rates. Actual billing can differ."' if name == "Estimated cost" else ""
        control = ""
        if window.daily_points:
            control = (
                f'<button type="button" class="metric-link" data-metric="{field}" '
                f'aria-label="Chart daily {name.lower()}" aria-pressed="false">'
                '<svg viewBox="0 0 86 30" aria-hidden="true"></svg></button>'
            )
        cards.append(f"""
          <div class="readout"{hint}>
            <div><i>{icon(name)}</i>{name}</div>{control}
            <strong>{formatted}</strong><small>{note}</small>
          </div>""")
    return '<div class="readouts">' + "".join(cards) + "</div>"


def _project_mix(window: DashboardWindow) -> str:
    total = window.summary.total_tokens
    projects = [(p.name, p.total_tokens) for p in window.projects[:4] if p.total_tokens]
    remainder = total - sum(value for _, value in projects)
    if remainder > 0:
        projects.append(("Other projects", remainder))
    details = '<button type="button" data-open-projects>Details ↗</button>' if window.project_drilldowns else ""
    rings = []
    labels = []
    offset = 0.0
    for (name, value), color in zip(projects, ("#5260f5", "#2ac4ad", "#ffad54", "#ab76ee", "#bcc5dc")):
        share = 100 * value / total
        gap = min(share / 4, 0.6) if len(projects) > 1 else 0
        rings.append(
            f'<circle cx="60" cy="60" r="51" pathLength="100" stroke="{color}" '
            f'stroke-dasharray="{share - gap} {100 - share + gap}" stroke-dashoffset="{-offset}"/>'
        )
        offset += share
        labels.append(
            f'<li style="--dot:{color}"><span>{escape(name)}</span>'
            f"<strong>{value:,}</strong><small>{share:.1f}%</small></li>"
        )
    return f"""
        <section class="mix">
          <div class="chart-head"><h3>Tokens by project</h3>
            {details}</div>
          <div class="ring">
            <svg viewBox="0 0 120 120" fill="none" stroke-width="15" aria-hidden="true">
              <g transform="rotate(-90 60 60)">{"".join(rings)}</g>
            </svg>
            <div><strong>{projects[0][1] / total:.0%}</strong>Top project</div>
          </div>
          <ul>{"".join(labels)}</ul>
        </section>"""


def overview(window: DashboardWindow, changes: str = "") -> str:
    if not window.summary.sessions:
        return """
          <div class="no-data">
            <h3>No sessions in this view</h3>
            <p>Try a wider date range or check which session folders were read.</p>
            <button type="button" data-all-history>Show all history</button>
            <button type="button" data-check-sources>Check data sources</button>
          </div>"""
    cards = _metrics(window)
    if window.summary.unrated_sessions:
        cards += "<p>Includes fallback pricing for unidentified rates</p>"
    chart = ""
    if window.daily_points:
        points = escape(json.dumps([p.to_dict() for p in window.daily_points], separators=(",", ":")))
        chart = f"""
          <section class="trend" data-series="{points}">
            <div class="chart-head">
              <h3>Daily usage{" · Last 90 days" if window.key == "all" and len(window.daily_points) == 90 else ""}</h3>
              <select aria-label="Daily metric">
                <option value="total_tokens">Tokens</option>
                <option value="estimated_cost_usd">Est. cost</option>
                <option value="sessions">Sessions</option>
                <option value="requests">Requests</option>
              </select>
              <div class="chart-types">
                <button type="button" aria-label="Line chart" aria-pressed="true">{icon("Graphs")}</button>
                <button type="button" aria-label="Bar chart" aria-pressed="false">{icon("Bars")}</button>
              </div>
            </div>
            <div class="plot" tabindex="0" role="slider" aria-label="Inspect daily usage">
              <svg aria-hidden="true"></svg><output hidden></output>
            </div>
            <div class="chart-foot"><span></span><button type="button" data-csv>{icon("Export")} CSV</button></div>
          </section>"""
    mix = _project_mix(window) if window.summary.total_tokens else ""
    return f'{cards}{changes}<div class="analysis">{chart}{mix}</div>'
