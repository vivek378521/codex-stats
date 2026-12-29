"""Assertions for the HTML renderer.

``display.py`` is the largest module in the project and the one that decides what a
reader actually sees, so these tests pin the panels it emits and the values inside
them. They assert on rendered text rather than markup shape, because the markup is
expected to change and the numbers are not.
"""

from __future__ import annotations

import base64
import gzip
import json
import sys
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codex_stats.cli import _build_scope, _build_window
from codex_stats.display import (
    WRAPPED_PYPI_URL,
    _compress_svg_assets,
    _fmt_idle,
    _format_branch_note,
    _format_branch_panel,
    _format_efficiency_panel,
    _format_provider_panel,
    _format_reasoning_hint,
    _wrapped_payload,
    format_dashboard_html,
    format_dashboard_svg_assets,
)
from codex_stats.metrics import summarize_takeaways
from codex_stats.models import (
    CACHED_SEPARATE,
    BehaviorSummary,
    CommitSession,
    DashboardData,
    FileEdit,
    RecentCommit,
    SessionDetails,
    SessionRecord,
    SourceHealth,
)
from codex_stats.sources import SOURCE_CODEX, SOURCE_OPENCODE

NOW = datetime(2026, 4, 3, 12, 0, tzinfo=UTC)


def detail(
    *,
    session_id: str = "s1",
    branch: str | None = "main",
    project: str = "alpha",
    model: str = "gpt-5.4",
    model_provider: str = "openai",
    days_ago: int = 0,
    total_tokens: int = 10_000,
    reasoning_tokens: int = 0,
    source: str = SOURCE_CODEX,
    file_edits: tuple = (),
    recorded_cost_usd: float | None = None,
) -> SessionDetails:
    created = NOW - timedelta(days=days_ago)
    return SessionDetails(
        session=SessionRecord(
            session_id=session_id,
            created_at=created,
            updated_at=created,
            cwd=f"/tmp/{project}",
            model=model,
            model_provider=model_provider,
            tokens_used=total_tokens,
            rollout_path=Path("/tmp/rollout.jsonl"),
            git_branch=branch,
            git_origin_url=None,
            source=source,
        ),
        request_count=4,
        input_tokens=total_tokens // 2,
        output_tokens=total_tokens // 4,
        cached_input_tokens=0,
        reasoning_output_tokens=reasoning_tokens,
        total_tokens_from_rollout=total_tokens,
        started_at=created,
        token_accounting=CACHED_SEPARATE,
        file_edits=file_edits,
        recorded_cost_usd=recorded_cost_usd,
    )


def edit(path: str, insertions: int, deletions: int) -> FileEdit:
    return FileEdit(path=path, action="updated", insertions=insertions, deletions=deletions)


def window_for(details: list[SessionDetails]) -> object:
    return _build_window(
        key="all",
        label="All Time",
        description="All recorded sessions.",
        current_details=details,
        previous_details=[],
        current_label="all time",
        previous_label="prior",
        trend_days=30,
        all_details=details,
        pricing=None,
        now=NOW,
    )


def empty_behavior() -> BehaviorSummary:
    return BehaviorSummary(
        total_calls=0,
        error_calls=0,
        repeated_calls=0,
        sessions_with_calls=0,
        abandoned_turns=0,
        read_calls=0,
        edit_calls=0,
        categories=[],
        tools=[],
        supported=False,
    )


class TagBalanceParser(HTMLParser):
    """Flags tags that are opened and never closed, or closed that were never opened.

    A dashboard that silently drops a closing tag still renders in a browser, so
    nothing else in the suite would notice.
    """

    VOID = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.VOID:
            return
        if not self.stack:
            self.errors.append(f"stray </{tag}>")
            return
        if self.stack[-1] == tag:
            self.stack.pop()
            return
        if tag in self.stack:
            while self.stack and self.stack[-1] != tag:
                self.errors.append(f"unclosed <{self.stack[-1]}>")
                self.stack.pop()
            if self.stack:
                self.stack.pop()
        else:
            self.errors.append(f"stray </{tag}>")


class BranchPanelTest(unittest.TestCase):
    def test_renders_each_branch_with_its_numbers(self) -> None:
        window = window_for([detail(session_id="a", branch="feature", total_tokens=40_000)])
        html = _format_branch_panel(window)
        self.assertIn("<h2>Branches</h2>", html)
        self.assertIn("feature", html)
        self.assertIn("40,000", html)
        self.assertIn("alpha", html)

    def test_marks_quiet_branches_and_totals_their_spend(self) -> None:
        window = window_for(
            [
                detail(session_id="a", branch="shipped", days_ago=0),
                detail(session_id="b", branch="dropped", days_ago=45, total_tokens=80_000),
            ]
        )
        html = _format_branch_panel(window)
        self.assertIn("dropped", html)
        self.assertIn("is-idle", html)
        self.assertIn("Went quiet", html)
        self.assertIn("Idle spend", html)
        # A branch only earns the idle marker after the threshold, not just for being old.
        self.assertEqual(html.count("is-idle"), 1)

    def test_reports_no_idle_spend_when_nothing_went_quiet(self) -> None:
        window = window_for([detail(branch="fresh", days_ago=1)])
        html = _format_branch_panel(window)
        self.assertNotIn("is-idle", html)
        self.assertIn("<strong>None</strong><span>Idle spend</span>", html)

    def test_shows_repository_under_each_branch_name(self) -> None:
        window = window_for([detail(branch="main", project="beta")])
        self.assertIn('<span class="cell-sub">beta</span>', _format_branch_panel(window))

    def test_escapes_branch_and_project_names(self) -> None:
        window = window_for([detail(branch="<script>x</script>", project="a&b")])
        html = _format_branch_panel(window)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("a&amp;b", html)

    def test_empty_state_when_the_scope_records_no_branches(self) -> None:
        window = window_for([detail(branch=None)])
        html = _format_branch_panel(window)
        self.assertIn("No branch data for this view.", html)
        # The empty state has to name the limitation, or a quiet week looks like no work.
        self.assertIn("OpenCode and DeepSeek Harness never record one", html)

    def test_empty_state_when_there_is_no_summary_at_all(self) -> None:
        class NoBranches:
            branches = None

        self.assertIn("No branch data", _format_branch_panel(NoBranches()))

    def test_table_header_names_every_rendered_column(self) -> None:
        window = window_for([detail(branch="main")])
        html = _format_branch_panel(window)
        for column in ("Branch", "Sessions", "Tokens/session", "Tokens", "Cost", "Last active"):
            self.assertIn(f"<th>{column}</th>", html)

    def test_note_reports_untracked_sessions(self) -> None:
        window = window_for([detail(session_id="a", branch="main"), detail(session_id="b", branch=None)])
        note = _format_branch_note(window.branches)
        self.assertIn("1 of 2 sessions", note)
        self.assertIn("1 not recorded on a branch", note)

    def test_note_names_the_worst_quiet_branch(self) -> None:
        window = window_for([detail(session_id="a", branch="cold", days_ago=30)])
        note = _format_branch_note(window.branches)
        self.assertIn("alpha / cold", note)
        self.assertIn("30 days", note)


class ProviderPanelTest(unittest.TestCase):
    def test_lists_vendors_with_cost_share(self) -> None:
        window = window_for(
            [
                detail(session_id="a", model="gpt-5.4", model_provider="openai", total_tokens=80_000),
                detail(session_id="b", model="claude-opus-5", model_provider="anthropic", total_tokens=20_000),
            ]
        )
        html = _format_provider_panel(window)
        self.assertIn("<h2>Providers</h2>", html)
        self.assertIn("OpenAI", html)
        self.assertIn("Anthropic", html)
        self.assertIn("Cost Share by Vendor", html)

    def test_explains_unattributed_spend_instead_of_hiding_it(self) -> None:
        window = window_for(
            [
                detail(session_id="a", model="gpt-5.4", model_provider="openai"),
                detail(session_id="b", model="big-pickle", model_provider="opencode"),
            ]
        )
        html = _format_provider_panel(window)
        self.assertIn("Unidentified", html)
        self.assertIn("internal codename", html)

    def test_no_codename_note_when_everything_resolved(self) -> None:
        window = window_for([detail(model="gpt-5.4", model_provider="openai")])
        self.assertNotIn("internal codename", _format_provider_panel(window))

    def test_table_header_names_every_rendered_column(self) -> None:
        html = _format_provider_panel(window_for([detail()]))
        for column in ("Vendor", "Sessions", "Tokens", "Cost", "Share"):
            self.assertIn(f"<th>{column}</th>", html)

    def test_escapes_vendor_names(self) -> None:
        window = window_for([detail(model="&<>", model_provider="x")])
        self.assertNotIn("<>", _format_provider_panel(window))

    def test_empty_state_without_sessions(self) -> None:
        html = _format_provider_panel(window_for([]))
        self.assertIn("No provider data for this view.", html)


class EfficiencyPanelTest(unittest.TestCase):
    """The panel that answers "what did the money buy".

    Its hardest requirement is restraint: a tool that records no file edits must
    produce an explanation, never a number. Any ratio invented from a missing
    denominator would rank the least measurable tool as the most expensive one.
    """

    def test_reports_cost_per_line_when_edits_are_recorded(self) -> None:
        window = window_for(
            [detail(session_id="a", file_edits=(edit("/a.py", 1000, 0),))]
        )
        html = _format_efficiency_panel(window)
        self.assertIn("<h2>Efficiency</h2>", html)
        self.assertIn("Cost per 1k lines changed", html)
        self.assertIn("1,000", html)

    def test_explains_itself_when_the_only_source_records_no_edits(self) -> None:
        window = window_for([detail(source=SOURCE_OPENCODE)])
        html = _format_efficiency_panel(window)
        self.assertIn("records no file changes", html)
        self.assertIn("OpenCode", html)
        self.assertNotIn("Cost per 1k lines changed", html)
        self.assertNotIn("Cost per file touched", html)

    def test_tracked_sessions_with_no_edits_report_counts_not_ratios(self) -> None:
        window = window_for([detail(session_id="a"), detail(session_id="b")])
        html = _format_efficiency_panel(window)
        self.assertIn("changed nothing", html)
        self.assertNotIn("Cost per 1k lines changed", html)

    def test_names_the_untracked_spend_it_excluded(self) -> None:
        window = window_for(
            [
                detail(session_id="a", file_edits=(edit("/a.py", 500, 0),)),
                detail(session_id="o", source=SOURCE_OPENCODE),
            ]
        )
        html = _format_efficiency_panel(window)
        self.assertIn("excluded from every ratio", html)
        self.assertIn("OpenCode", html)

    def test_lists_rewritten_files_with_their_net_change(self) -> None:
        window = window_for(
            [
                detail(session_id="a", file_edits=(edit("/hot.py", 10, 0),)),
                detail(session_id="b", file_edits=(edit("/hot.py", 10, 40),)),
            ]
        )
        html = _format_efficiency_panel(window)
        self.assertIn("Most Rewritten Files", html)
        self.assertIn("/hot.py", html)
        for column in ("File", "Sessions", "Added", "Removed", "Net"):
            self.assertIn(f"<th>{column}</th>", html)

    def test_escapes_paths_in_the_hotspot_table(self) -> None:
        window = window_for(
            [
                detail(session_id="a", file_edits=(edit("/<script>.py", 10, 0),)),
                detail(session_id="b", file_edits=(edit("/<script>.py", 10, 0),)),
            ]
        )
        html = _format_efficiency_panel(window)
        self.assertNotIn("<script>", html)

    def test_tool_table_keeps_unmeasurable_tools_with_their_spend(self) -> None:
        window = _build_window(
            key="all",
            label="All Time",
            description="All recorded sessions.",
            current_details=[
                detail(session_id="c", file_edits=(edit("/a.py", 1000, 0),)),
                detail(session_id="o", source=SOURCE_OPENCODE),
            ],
            previous_details=[],
            current_label="all time",
            previous_label="prior",
            trend_days=30,
            all_details=[],
            pricing=None,
            now=NOW,
            build_tool_breakdown=True,
        )
        html = _format_efficiency_panel(window)
        self.assertIn("Cost per 1k Lines by Tool", html)
        self.assertIn("OpenCode", html)
        # Present, labelled, and not given a fabricated ratio.
        self.assertIn("Not recorded", html)

    def test_no_panel_without_a_summary(self) -> None:
        window = window_for([detail()])
        object.__setattr__(window, "efficiency", None)
        self.assertEqual(_format_efficiency_panel(window), "")


class ReasoningHintTest(unittest.TestCase):
    def test_hint_reports_the_token_count_when_present(self) -> None:
        window = window_for([detail(total_tokens=1_000, reasoning_tokens=250)])
        self.assertIn("250 tokens, billed as output", _format_reasoning_hint(window.summary))

    def test_hint_says_not_reported_when_absent(self) -> None:
        window = window_for([detail(reasoning_tokens=0)])
        hint = _format_reasoning_hint(window.summary)
        self.assertIn("Not reported by these tools", hint)
        self.assertNotIn("billed as output", hint)

    def test_tile_shows_a_share_when_reasoning_exists(self) -> None:
        html = format_dashboard_html(
            DashboardData(generated_at=NOW, windows=[window_for([detail(total_tokens=1_000, reasoning_tokens=250)])])
        )
        self.assertIn("Reasoning share", html)
        self.assertIn("250 tokens, billed as output", html)

    def test_tile_shows_not_applicable_without_reasoning(self) -> None:
        html = format_dashboard_html(
            DashboardData(generated_at=NOW, windows=[window_for([detail(reasoning_tokens=0)])])
        )
        self.assertIn("Not reported by these tools", html)


class IdleLabelTest(unittest.TestCase):
    def test_recent_and_future_read_as_today(self) -> None:
        self.assertEqual(_fmt_idle(0), "today")
        self.assertEqual(_fmt_idle(-3), "today")

    def test_singular_and_plural_days(self) -> None:
        self.assertEqual(_fmt_idle(1), "1 day ago")
        self.assertEqual(_fmt_idle(2), "2 days ago")

    def test_switches_to_months_past_a_month(self) -> None:
        self.assertEqual(_fmt_idle(29), "29 days ago")
        self.assertEqual(_fmt_idle(30), "1 mo ago")
        self.assertEqual(_fmt_idle(75), "2 mo ago")


class OverviewTest(unittest.TestCase):
    def test_daily_series_keeps_quiet_days_after_last_session(self) -> None:
        scope = _build_scope(
            key="codex", label="Codex", description="", source="codex",
            details=[detail(days_ago=4, recorded_cost_usd=0.75)], pricing=None, now=NOW,
        )
        lifetime = next(window for window in scope.windows if window.key == "all")
        html = format_dashboard_html(DashboardData(generated_at=NOW, windows=[lifetime]))
        series = json.loads(unescape(html.split('data-series="', 1)[1].split('"', 1)[0]))
        self.assertEqual(len(series), 5)
        self.assertEqual(series[0], {
            "day": "2026-03-30", "total_tokens": 10_000, "requests": 4, "estimated_cost_usd": 0.75, "sessions": 1,
        })
        self.assertEqual(series[-1]["total_tokens"], 0)
        self.assertIn("data-csv", html)

    def test_mix_counts_projects_outside_the_top_four_and_escapes_names(self) -> None:
        sessions = [detail(session_id=str(i), project=f"<project{i}>", total_tokens=1000 * i)
                    for i in range(1, 12)]
        html = format_dashboard_html(DashboardData(generated_at=NOW, windows=[window_for(sessions)]))
        self.assertIn("&lt;project11&gt;", html)
        self.assertIn("<span>Other projects</span><strong>28,000</strong>", html)
        self.assertNotIn("<project11>", html)


class SummaryCostChangeTest(unittest.TestCase):
    def week(self, current, previous):
        return _build_window(
            key="week", label="Week", description="", current_details=current, previous_details=previous,
            current_label="last 7 days", previous_label="previous 7 days", trend_days=7,
            all_details=current + previous, pricing=None, now=NOW,
        )

    def test_increase_finds_largest_change_even_outside_top_projects(self) -> None:
        steady = [detail(project=f"steady-{i}", total_tokens=500_000, recorded_cost_usd=20) for i in range(11)]
        current = steady + [detail(project="new&small", total_tokens=10, recorded_cost_usd=8)]
        previous = steady + [detail(project="finished", recorded_cost_usd=5)]
        week = self.week(current, previous)
        change = week.project_cost_change
        self.assertEqual(week.comparison.cost_delta_usd, 3)
        self.assertEqual(change.name, "new&small")
        self.assertEqual(change.previous.sessions, 0)
        self.assertEqual(change.current.estimated_cost_usd, 8)
        html = format_dashboard_html(DashboardData(generated_at=NOW, windows=[week]))
        self.assertIn("What changed?", html)
        self.assertIn("Up $3.00 vs. previous 7 days", html)
        self.assertIn("new&amp;small</strong> rose by $8.00", html)

    def test_decrease_matches_paths_and_includes_departed_projects(self) -> None:
        week = self.week([detail(project="new/api", recorded_cost_usd=2)],
                         [detail(project="old/api", recorded_cost_usd=9)])
        change = week.project_cost_change
        self.assertEqual(change.name, "old/api")
        self.assertEqual(change.current.sessions, 0)
        self.assertEqual(change.previous.sessions, 1)
        html = format_dashboard_html(DashboardData(generated_at=NOW, windows=[week]))
        self.assertIn("Down $7.00 vs. previous 7 days", html)
        self.assertIn("old/api</strong> fell by $9.00", html)

    def test_no_comparison_with_missing_period_or_no_visible_change(self) -> None:
        data = [detail(recorded_cost_usd=2.001)]
        for current, previous in [(data, []), ([], data), (data, data), (data, [detail(recorded_cost_usd=2)])]:
            self.assertIsNone(self.week(current, previous).project_cost_change)


class DashboardStructureTest(unittest.TestCase):
    def _render(self, details: list[SessionDetails], **dashboard_kwargs) -> str:
        return format_dashboard_html(
            DashboardData(generated_at=NOW, windows=[window_for(details)], **dashboard_kwargs)
        )

    def test_output_is_balanced_markup(self) -> None:
        parser = TagBalanceParser()
        parser.feed(self._render([detail(), detail(session_id="b", project="beta")]))
        self.assertEqual(parser.errors, [])
        self.assertEqual(parser.stack, [])

    def test_session_rows_render_an_expandable_detail_row(self) -> None:
        html = self._render(
            [
                detail(
                    session_id="abcdef",
                    project="alpha",
                    model="gpt-5.4",
                    branch="feature/x",
                    file_edits=(edit("src/app.py", 12, 3),),
                )
            ]
        )
        # The top-sessions rows are clickable, keyed to a hidden expansion row.
        self.assertIn('<tr class="session-row"', html)
        self.assertIn('data-session-id="abcdef"', html)
        self.assertIn('data-session-expansion="abcdef"', html)
        self.assertIn('<tr class="session-expansion"', html)
        # The expansion opens the branch, the split, and the files behind one
        # session, and stays cold until clicked.
        self.assertIn("<strong>Branch</strong>", html)
        self.assertIn("feature/x", html)
        self.assertIn("Files edited", html)
        self.assertIn("src/app.py", html)
        self.assertIn("hidden", html)

    def test_recent_commits_show_estimated_costs(self) -> None:
        window = window_for([detail()])
        commits = [
            RecentCommit(
                hash="a" * 40,
                short_hash="aaaaaaa",
                committed_at=NOW,
                subject="Ship the recent commits panel",
                estimated_cost_usd=12.34,
                sessions=3,
                session_details=(
                    CommitSession(
                        session_id="sess-123456789",
                        started_at=NOW,
                        model="gpt-5.4",
                        source="codex",
                        estimated_cost_usd=12.34,
                        total_tokens=10_000,
                        requests=4,
                        edit_count=6,
                        file_count=2,
                        top_files=("cli.py", "display.py"),
                        top_tools=("read", "bash"),
                        tool_calls=9,
                    ),
                ),
            )
        ]
        html = format_dashboard_html(
            DashboardData(generated_at=NOW, windows=[window], recent_commits=commits)
        )
        self.assertIn("Recent commits", html)
        self.assertIn("What work cost", html)
        self.assertIn("Ship the recent commits panel", html)
        self.assertIn("$12.34", html)
        self.assertIn("3 sessions", html)
        self.assertIn("nearest commit", html)
        self.assertIn("data-commit-toggle", html)
        self.assertIn("data-commit-sessions", html)
        self.assertIn("sess-12345", html)
        self.assertIn("6 edits across 2 files: cli.py, display.py", html)
        self.assertIn("10,000 tokens", html)

    def test_project_policy_button_offers_a_new_file(self) -> None:
        window = window_for([detail()])
        drilldown = window.project_drilldowns[0]
        patched = replace(
            drilldown,
            policy_filename="AGENTS.codex-stats.md",
            policy_markdown="# Project policy\n",
        )
        window = replace(window, project_drilldowns=[patched])
        html = format_dashboard_html(DashboardData(generated_at=NOW, windows=[window]))
        self.assertIn("Generate policy file", html)
        self.assertIn("data-policy-json", html)
        self.assertIn("AGENTS.codex-stats.md", html)
        self.assertIn("data-policy-dialog", html)
        self.assertIn("data-policy-markdown", html)
        self.assertIn("Copy markdown", html)
        self.assertIn("Existing instructions were not changed", html)

    def test_output_is_balanced_when_empty(self) -> None:
        parser = TagBalanceParser()
        parser.feed(self._render([]))
        self.assertEqual(parser.errors, [])
        self.assertEqual(parser.stack, [])

    def test_every_tab_and_window_is_present(self) -> None:
        scope = _build_scope(
            key="codex",
            label="Codex",
            description="Codex only.",
            source="codex",
            details=[detail()],
            pricing=None,
            now=NOW,
        )
        html = format_dashboard_html(DashboardData(generated_at=NOW, scopes=[scope]))
        # The scope tab row, then the window row, which is labelled for humans
        # rather than by key.
        self.assertIn(">Codex<", html)
        for label in ("Today", "Last 7 Days", "Last 30 Days", "All Time"):
            self.assertIn(f">{label}<", html)

    def test_view_toggle_separates_graphs_from_stats(self) -> None:
        html = self._render([detail()])
        self.assertIn('data-view-button="visual"', html)
        self.assertIn('data-view-button="stats"', html)
        self.assertIn('data-view="visual"', html)
        self.assertIn('data-view="stats"', html)
        self.assertIn("<h2>Visual Summary</h2>", html)
        self.assertIn("Token Mix", html)
        self.assertIn("Spend: This Window vs Previous", html)
        self.assertIn("Requests Trend", html)
        self.assertIn("Cost per Request", html)
        self.assertIn("Health Signals", html)

    def test_graphs_use_geometry_driven_animations(self) -> None:
        html = self._render([detail()])
        self.assertIn("@keyframes donut-draw", html)
        self.assertIn("@keyframes line-draw", html)
        self.assertIn("@keyframes grow-x", html)
        self.assertIn("@keyframes cell-pop", html)
        self.assertIn('class="donut-ring"', html)
        self.assertIn('class="chart-line" pathLength="1"', html)
        self.assertIn("Session Cost vs Tokens", html)
        self.assertIn("Activity Calendar", html)
        self.assertIn('key === "g"', html)
        self.assertIn('key === "s"', html)
        self.assertIn("No comparable previous window yet.", html)

    def test_all_four_windows_render_their_own_panels(self) -> None:
        scope = _build_scope(
            key="codex",
            label="Codex",
            description="Codex only.",
            source="codex",
            details=[detail()],
            pricing=None,
            now=NOW,
        )
        html = format_dashboard_html(DashboardData(generated_at=NOW, scopes=[scope]))
        for window in scope.windows:
            with self.subTest(window=window.key):
                self.assertIn(f'data-window="{window.key}"', html)
        # One populated branch panel per window, since all four read the same details.
        self.assertEqual(html.count("<h2>Branches</h2>"), 4)
        self.assertEqual(html.count("<h2>Providers</h2>"), 4)

    def test_coverage_note_is_rendered_once_for_the_page(self) -> None:
        # A bounded history qualifies every number on the page, so it belongs above
        # the tabs once rather than repeated inside all twenty windows.
        html = self._render([detail()], coverage_note="Showing 10 of 99 sessions.")
        self.assertEqual(html.count("Showing 10 of 99 sessions."), 1)

    def test_coverage_note_absent_by_default(self) -> None:
        self.assertNotIn("Partial history.", self._render([detail()]))

    def test_generation_time_is_shown(self) -> None:
        self.assertIn("2026-04-03 12:00 UTC", self._render([detail()]))

    def test_branch_and_provider_panels_are_present_on_a_populated_window(self) -> None:
        html = self._render([detail(branch="main")])
        self.assertIn("<h2>Branches</h2>", html)
        self.assertIn("<h2>Providers</h2>", html)


class WrappedTest(unittest.TestCase):
    def _dashboard(self, details: list[SessionDetails]) -> DashboardData:
        return DashboardData(generated_at=NOW, windows=[window_for(details)])

    def test_payload_uses_the_all_time_overview_totals(self) -> None:
        payload = _wrapped_payload(
            self._dashboard(
                [
                    detail(session_id="a", total_tokens=10_000),
                    detail(session_id="b", project="beta", total_tokens=20_000),
                ]
            )
        )
        self.assertEqual(payload["totalTokens"], 30_000)
        self.assertEqual(len(payload["hourlyTokens"]), 24)
        self.assertEqual(sum(payload["hourlyTokens"]), 30_000)
        self.assertEqual(payload["sessions"], 2)
        self.assertEqual(payload["requests"], 8)
        self.assertEqual(payload["topModel"], "gpt-5.4")
        self.assertIn(payload["topProject"], {"alpha", "beta"})
        self.assertEqual(payload["pypiUrl"], WRAPPED_PYPI_URL)
        self.assertEqual(payload["generatedAt"], NOW.isoformat())

    def test_wrapped_records_include_old_sessions_and_use_rolling_hours(self) -> None:
        first = replace(detail(days_ago=120, total_tokens=90_000), request_times=(60, 61, 62, None))
        second = replace(detail(session_id="b", project="beta"), request_count=3, request_times=(119, 3659, 3660))
        records = _wrapped_payload(self._dashboard([first, second]))["records"]
        self.assertEqual(records["bestDayTokens"], 90_000)
        self.assertEqual(records["bestDay"], (NOW.date() - timedelta(days=120)).isoformat())
        self.assertEqual(records["activeDays"], 2)
        self.assertEqual(records["projects"], 2)
        self.assertEqual(records["recentDays"], [0] * 83 + [10_000])
        self.assertEqual(records["maxRequests"], 4)
        self.assertNotIn("sessionsPerMinute", records)
        self.assertEqual(records["requestsPerHour"], 5)

    def test_wrapped_agent_mix_counts_each_session_once_even_with_missing_or_aliased_models(self) -> None:
        data = self._dashboard([
            detail(session_id="a", source="opencode", model="big-pickle", total_tokens=700),
            detail(session_id="b", source="opencode", model="gpt-5", total_tokens=10),
            detail(session_id="c", source="claude", model="stealth", total_tokens=50),
            detail(session_id="d", source="codex", model="", total_tokens=200),
            detail(session_id="e", source="dsh", total_tokens=30),
            detail(session_id="f", source="hermes", total_tokens=8),
            replace(detail(session_id="g", source="t3", total_tokens=2), model_tokens=(("a", 1), ("b", 1))),
        ])
        payload = _wrapped_payload(data)
        self.assertEqual(payload["totalTokens"], 1000)
        self.assertEqual(payload["tools"], [
            {"label": "OpenCode", "tokens": 710},
            {"label": "Codex", "tokens": 200},
            {"label": "Claude Code", "tokens": 50},
            {"label": "DeepSeek Harness", "tokens": 30},
            {"label": "Hermes", "tokens": 8},
            {"label": "T3 Code", "tokens": 2},
        ])
        self.assertIn("AGENT MIX", format_dashboard_html(data))

    def test_wrapped_groups_models_across_tools_without_guessing_aliases(self) -> None:
        records = _wrapped_payload(self._dashboard([
            detail(session_id="a", model="deepseek-v3", source="opencode", model_provider="opencode", total_tokens=30_000),
            detail(session_id="b", model="anthropic/claude-opus-4", source="claude", total_tokens=20_000),
            detail(session_id="c"),
            detail(session_id="d", source="opencode", model_provider="opencode", model="alias", total_tokens=500),
        ]))["records"]
        self.assertEqual(records["families"], [
            {"name": "DeepSeek", "tokens": 30_000},
            {"name": "Claude", "tokens": 20_000},
            {"name": "OpenAI GPT", "tokens": 10_000},
            {"name": "Unknown", "tokens": 500},
        ])

    def test_model_families_do_not_depend_on_harness(self) -> None:
        records = _wrapped_payload(self._dashboard([
            detail(model="deepseek-r1-distill-llama", source="new-wrapper"),
            detail(session_id="b", model="router/deepseek-v3", source="codex"),
            detail(session_id="c", model="opaque-alias", model_provider="openai"),
        ]))["records"]
        self.assertEqual(records["families"], [
            {"name": "DeepSeek", "tokens": 20_000},
            {"name": "Unknown", "tokens": 10_000},
        ])

    def test_wrapped_records_without_request_times(self) -> None:
        records = _wrapped_payload(self._dashboard([detail(), detail(session_id="b")]))["records"]
        self.assertEqual(records["requestsPerHour"], 0)
        self.assertEqual(records["activeDays"], 1)
        self.assertEqual(records["bestDayTokens"], 20_000)

    def test_wrapped_uses_all_time_even_when_week_is_last(self) -> None:
        recent = detail(total_tokens=10_000)
        older = detail(session_id="older", days_ago=35, total_tokens=90_000)
        week = replace(window_for([recent]), key="week")
        lifetime = window_for([recent, older])
        dashboard = DashboardData(generated_at=NOW, windows=[lifetime, week])
        self.assertEqual(_wrapped_payload(dashboard)["totalTokens"], 100_000)

        partial = DashboardData(generated_at=NOW, windows=[week])
        self.assertEqual(_wrapped_payload(partial)["totalTokens"], 0)

    def test_dashboard_renders_the_wrapped_dialog_and_image_share_actions(self) -> None:
        html = format_dashboard_html(self._dashboard([detail()]))
        self.assertIn("data-wrapped-dialog", html)
        self.assertIn("Token Wrapped", html)
        toolbar, share_menu = html.split('<dialog class="export-menu"', 1)
        self.assertIn('data-action="open-wrapped"', toolbar.split('<div class="view-tabs"', 1)[1])
        self.assertIn('data-action="open-wrapped"', share_menu.split("</dialog>", 1)[0])
        self.assertIn("Show my wrap", html)
        self.assertIn('data-wrapped-share="x"', html)
        self.assertIn('data-wrapped-share="linkedin"', html)
        self.assertIn("data-wrapped-copy", html)
        self.assertIn("Copy wrapped image", html)
        self.assertIn("Share on X", html)
        self.assertIn("Share on LinkedIn", html)
        self.assertIn("data-wrapped-download", html)
        self.assertIn("data-wrapped-share-status", html)
        self.assertIn("renderWrappedCard", html)
        self.assertNotIn("sessions prompted", html)
        self.assertIn("wrapped-days", html)
        self.assertIn('class="wrapped-motion"', html)
        self.assertIn("wrapped-share-links", html)
        self.assertIn("navigator.share", html)
        self.assertIn("ClipboardItem", html)
        self.assertIn("animateWrappedPoster", html)
        self.assertIn("twitter.com/intent/tweet", html)
        self.assertIn("linkedin.com/feed/?shareActive=true", html)
        self.assertIn("pypi.org/project/agenting-desk", html)

    def test_empty_dashboard_still_renders_valid_wrapped_markup(self) -> None:
        html = format_dashboard_html(self._dashboard([]))
        parser = TagBalanceParser()
        parser.feed(html)
        self.assertEqual(parser.errors, [])
        self.assertEqual(parser.stack, [])
        self.assertIn("No token history yet", html)

    def test_wrapped_payload_escapes_user_controlled_names(self) -> None:
        payload = "</script><script>alert(3)</script>"
        html = format_dashboard_html(
            self._dashboard([detail(model=payload, project=payload)])
        )
        self.assertNotIn(payload, html)
        self.assertIn("\\u003c/script\\u003e", html)


class SvgAssetTest(unittest.TestCase):
    def test_assets_are_well_formed_svg_documents(self) -> None:
        window = window_for([detail()])
        assets = format_dashboard_svg_assets(window, scope_label="Codex")
        self.assertTrue(assets)
        for name, svg in assets.items():
            with self.subTest(asset=name):
                self.assertTrue(svg.startswith("<svg"), svg[:40])
                self.assertIn("</svg>", svg)

    def test_assets_survive_json_round_trip(self) -> None:
        # The page embeds these through JSON.stringify, so a stray quote would
        # break the export path rather than the initial render.
        window = window_for([detail(branch="quote\"branch")])
        assets = format_dashboard_svg_assets(window, scope_label="Codex")
        restored = json.loads(json.dumps(assets))
        self.assertEqual(set(restored), set(assets))

    def test_embedded_assets_are_gzip_payloads_that_decode_cleanly(self) -> None:
        window = window_for([detail()])
        assets = _compress_svg_assets(format_dashboard_svg_assets(window, scope_label="Codex"))
        for name, payload in assets.items():
            with self.subTest(asset=name):
                self.assertNotIn("<svg", payload)
                decoded = gzip.decompress(base64.b64decode(payload)).decode("utf-8")
                self.assertTrue(decoded.startswith("<svg"), decoded[:40])
                self.assertIn("</svg>", decoded)


class TakeawayWiringTest(unittest.TestCase):
    def test_quiet_branch_facts_survive_a_full_takeaway_list(self) -> None:
        window = window_for(
            [
                detail(session_id="a", branch="shipped", days_ago=0),
                detail(session_id="b", branch="forgotten", days_ago=60, total_tokens=90_000),
            ]
        )
        lines = summarize_takeaways(
            summary=window.summary,
            comparison=window.comparison,
            costs=window.costs,
            insights=window.insights,
            file_impact=window.file_impact,
            behavior=empty_behavior(),
            branches=window.branches,
        )
        self.assertTrue(any("forgotten" in line for line in lines), lines)


if __name__ == "__main__":
    unittest.main()

class ScriptEscapingTests(unittest.TestCase):
    def test_model_name_cannot_break_out_of_the_script_block(self) -> None:
        payload = "</script><script>alert(2)</script>"
        html = format_dashboard_html(
            DashboardData(generated_at=NOW, windows=[window_for([detail(model=payload)])])
        )
        self.assertNotIn("</script><script>alert(2)</script>", html)
        self.assertIn("\\u003c/script\\u003e", html)


class SourceHealthAndSearchTests(unittest.TestCase):
    def test_health_panel_names_failures_and_search_is_present(self) -> None:
        health = [
            SourceHealth("codex", "Codex", True, "/tmp/codex", 1),
            SourceHealth("dsh", "DeepSeek Harness", True, "/tmp/dsh", 0, "no decoder", "RuntimeError: boom"),
        ]
        html = format_dashboard_html(
            DashboardData(
                generated_at=NOW,
                windows=[window_for([detail()])],
                source_health=health,
            )
        )
        self.assertIn("data-dashboard-search", html)
        self.assertIn("Data sources", html)
        self.assertIn("RuntimeError: boom", html)
        self.assertIn("no decoder", html)
