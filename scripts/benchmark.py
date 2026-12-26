"""Run with PYTHONPATH=src python scripts/benchmark.py. No user data or network."""

from dataclasses import replace
from pathlib import Path
from time import perf_counter

from build_demo import AS_OF, sample_session

from codex_stats.canvas import build_canvas_snapshot
from codex_stats.cli import _build_scope
from codex_stats.config import BudgetConfig, PricingConfig
from codex_stats.display import format_dashboard_html
from codex_stats.insights import comparison_data
from codex_stats.models import DashboardData


def benchmark(size: int, output: Path | None = None) -> None:
    pricing = PricingConfig()
    sessions = []
    for i in range(size):
        item = sample_session(i % 365)
        sessions.append(replace(item, session=replace(item.session, session_id=str(i))))
    start = perf_counter()
    scope = _build_scope(
        key="overview",
        label="Overview",
        description="Benchmark",
        source="all",
        details=sessions,
        pricing=pricing,
        now=AS_OF,
        build_tool_breakdown=True,
    )
    data = DashboardData(
        generated_at=AS_OF,
        scopes=[scope],
        comparisons=comparison_data(sessions, AS_OF, pricing, BudgetConfig()),
        canvas=build_canvas_snapshot(sessions, generated_at=AS_OF, pricing=pricing).to_dict(),
    )
    built = perf_counter()
    html = format_dashboard_html(data).encode()
    size_mb = len(html) / 1e6
    print(
        f"{size:,} sessions | compute {built - start:.2f}s | HTML {perf_counter() - built:.2f}s | {size_mb:.1f} MB",
        flush=True,
    )
    if output is not None:
        output.write_bytes(html)


if __name__ == "__main__":
    for size in (1000, 10000, 50000):
        benchmark(size)
