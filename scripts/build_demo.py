"""Write the website demo to stdout, using only fictional sessions.

With the two repositories side by side, run from the codex-stats checkout:
PYTHONPATH=src python3 scripts/build_demo.py > ../codex-stats-leaderboard/public/demo.html
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from codex_stats.canvas import build_canvas_snapshot
from codex_stats.cli import _build_scope
from codex_stats.config import BudgetConfig, PricingConfig
from codex_stats.insights import comparison_data
from codex_stats.display import format_dashboard_html
from codex_stats.models import CACHED_SEPARATE, DashboardData, FileEdit, SessionDetails, SessionRecord
from codex_stats.sources import SOURCE_CLAUDE, SOURCE_CODEX, source_label

AS_OF = datetime(2026, 4, 23, 18, tzinfo=UTC)
PROJECTS = ("notebook", "trail-map", "book-club")


def sample_session(days_ago: int, extra: int = 0) -> SessionDetails:
    # A map redesign makes the final week busier than the preceding weeks.
    redesign = not extra and days_ago < 7 and days_ago % 3 != 0
    project = "trail-map" if redesign else PROJECTS[(days_ago + extra) % len(PROJECTS)]
    source = SOURCE_CODEX if (days_ago + extra) % 2 == 0 else SOURCE_CLAUDE
    if days_ago == 0 and extra == 2:
        project = "notebook"  # Child of the first notebook session.
    model, provider = ("gpt-5.4", "openai") if source == SOURCE_CODEX else ("claude-sonnet-4.6", "anthropic")
    units = (19 if redesign else 3) + days_ago % 5
    total = units * 8000
    started = AS_OF - timedelta(days=days_ago, hours=2 + days_ago % 6 + 3 * extra)
    session = SessionRecord(
        session_id=f"demo-{days_ago:02}-{extra}",
        created_at=started,
        updated_at=started + timedelta(minutes=units * 3),
        cwd=f"/demo/{project}",
        model=model,
        model_provider=provider,
        tokens_used=total,
        rollout_path=Path(f"/demo/sessions/{days_ago}-{extra}.jsonl"),
        git_branch="map-redesign" if redesign else "main",
        git_origin_url=None,
        source=source,
    )
    return SessionDetails(
        session=session,
        request_count=units + (days_ago + extra) % 7,
        input_tokens=units * 3000,
        cached_input_tokens=units * 4000,
        output_tokens=units * 1000,
        reasoning_output_tokens=None,
        total_tokens_from_rollout=total,
        started_at=started,
        token_accounting=CACHED_SEPARATE,
        file_edits=(FileEdit(path=f"src/{project}.ts", action="updated", insertions=units * 3, deletions=units),),
    )


def build_demo() -> str:
    sessions = [sample_session(day) for day in range(365) if day < 7 or day % 3 == 1 or day % 7 == 0]
    for day, additional in enumerate((2, 1, 3, 0, 2, 1, 2)):
        sessions.extend(sample_session(day, extra) for extra in range(1, additional + 1))
    for day in range(32, 365, 11):
        sessions.extend(sample_session(day, extra) for extra in range(1, day % 5 + 1))
    pricing = PricingConfig()
    scopes = []
    for key in ("overview", SOURCE_CODEX, SOURCE_CLAUDE):
        overview = key == "overview"
        scopes.append(_build_scope(
            key=key,
            label="Overview" if overview else source_label(key),
            description="Fictional coding sessions",
            source="all" if overview else key,
            details=sessions if overview else [row for row in sessions if row.session.source == key],
            pricing=pricing,
            now=AS_OF,
            build_tool_breakdown=overview,
        ))
    # A fictional delegation example for the Canvas walkthrough. Preserve
    # the existing report's totals and use only identities in the demo.
    demo_sessions = [
        replace(
            item,
            parent_session_id="demo-00-0" if item.session.session_id == "demo-00-2" else None,
            last_turn_event="task_complete" if item.session.session_id in ("demo-00-0", "demo-00-2") else None,
            last_turn_at=item.session.updated_at if item.session.session_id in ("demo-00-0", "demo-00-2") else None,
        )
        for item in sessions
    ]
    canvas = build_canvas_snapshot(
        demo_sessions,
        generated_at=AS_OF,
        pricing=pricing,
        mode="demo",
    ).to_dict()
    titles = {
        "codex:demo-00-0": "Add reading list sync",
        "codex:demo-00-2": "Check duplicate bookmarks",
        "claude:demo-00-1": "Redesign the trail map",
    }
    for node in canvas["sessions"]:
        node["title"] = titles.get(node["id"], node["title"])
    return format_dashboard_html(
        DashboardData(generated_at=AS_OF, scopes=scopes, canvas=canvas,
                      comparisons=comparison_data(sessions, AS_OF, pricing, BudgetConfig())),
        demo=True,
    )


if __name__ == "__main__":
    # splitlines() treats control characters in xterm string literals as newlines.
    print("\n".join(line.rstrip() for line in build_demo().split("\n")))
