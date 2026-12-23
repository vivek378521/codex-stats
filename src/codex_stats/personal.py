"""Local activity, spending and Wrapped highlights for the standalone dashboard."""

import calendar
import json
from datetime import date
from html import escape

from .models import DashboardScope, DashboardWindow


def personality(window: DashboardWindow) -> dict[str, str]:
    summary = window.summary
    tools = sum(entry.total_tokens > 0 for entry in window.tool_breakdown or [])
    streak = summary.longest_active_streak_days
    share = summary.project_concentration_top1_pct or 0
    if summary.sessions < 3:
        name, reason = "The Trail Scout", "Your first sessions are on the map. Come back after three to see your style."
    elif streak >= 7:
        name, reason = "The Regular", f"You coded with an agent for {streak:,} days in a row."
    elif tools >= 3:
        name, reason = "The Conductor", f"You put {tools} different coding agents to work."
    elif share >= 0.75:
        name, reason = "The Deep Diver", f"One project accounted for {share:.0%} of your tokens."
    elif (summary.cache_ratio or 0) >= 0.6:
        name, reason = "The Archivist", f"Cached reads made up {summary.cache_ratio:.0%} of input tokens."
    else:
        name, reason = "The Explorer", f"Your agents handled {summary.requests:,} requests across {summary.sessions:,} sessions."
    return {"name": name, "reason": reason}


def comparison(window: DashboardWindow) -> str:
    if len(window.project_comparison or []) < 2:
        return ""
    rows = escape(json.dumps(window.project_comparison, separators=(",", ":")))
    return f"""
      <section class="insight compare" data-compare="{rows}">
        <h3>Compare projects</h3>
        <div class="pair">
          <span>{escape(window.label)}</span>
          <select aria-label="First project"></select>
          <select aria-label="Second project"></select>
        </div>
        <div class="compare-values" aria-live="polite"></div>
        <p>Edits show activity. A dash means unavailable.
        Cost per 1,000 lines uses only sessions from agents that track edits.</p>
      </section>"""


def personal(scope: DashboardScope, today: date) -> str:
    if not scope.windows:
        return ""
    window = scope.windows[0]
    costs = window.costs
    limit = window.runway.monthly_limit_usd if window.runway else None
    remaining = calendar.monthrange(today.year, today.month)[1] - today.day
    burn = costs.week_cost_usd / 7
    spent = costs.calendar_month_cost_usd
    forecast = ""
    if spent is not None and limit:
        estimate = spent + remaining * burn
        forecast = f"""
        <section class="insight forecast" data-estimate="{estimate}" data-spent="{spent}">
          <h3>{today:%B} forecast</h3>
          <strong>${estimate:,.2f}</strong>
          <p>${spent:,.2f} so far + {remaining} more {"day" if remaining == 1 else "days"}
          at ${burn:,.2f}/day, based on the last 7 days.</p>
          <label>Monthly budget ($)
            <input type="number" min="0.01" step="0.01" placeholder="Try a limit" value="{limit or ''}">
          </label>
          <div class="budget-track" hidden><i></i></div>
          <output aria-live="polite"></output>
          <small>Changes here only preview a budget.</small>
        </section>"""
    activity = escape(json.dumps(scope.activity, separators=(",", ":")))
    return f"""
      <div class="personal" data-personal="{escape(scope.key)}" hidden>
        <section class="insight calendar" data-activity="{activity}" data-today="{today.isoformat()}">
          <h3>Activity <small>Last 365 days · {escape(scope.label)}</small></h3>
          <div class="streaks"></div>
          <div class="year-scroll">
            <div class="year-grid" role="group" aria-label="Session days. Use the arrow keys to explore."></div>
          </div>
          <div class="year-key">
            <output aria-live="polite"></output>
            <span>Less <i></i><i></i><i></i><i></i><i></i> More</span>
          </div>
        </section>
        {forecast}
      </div>"""
