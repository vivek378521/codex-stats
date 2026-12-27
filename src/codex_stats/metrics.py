from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path
from statistics import median
from typing import Any

from .config import BudgetConfig, PricingConfig
from .models import (
    TOOL_CATEGORY_EDIT,
    TOOL_CATEGORY_LABELS,
    TOOL_CATEGORY_ORDER,
    TOOL_CATEGORY_OTHER,
    TOOL_CATEGORY_READ,
    BehaviorSummary,
    BranchActivity,
    BranchSummary,
    BreakdownEntry,
    CapabilityEntry,
    ChurnEntry,
    CompareReport,
    ContextHygieneSummary,
    CostSummary,
    DailyPoint,
    DashboardBadge,
    EfficiencySummary,
    EfficiencyTrend,
    EfficiencyTrendPoint,
    FileImpactEntry,
    HeatmapCell,
    HistoryEntry,
    InsightReport,
    LeakEntry,
    LeakSummary,
    OutcomeSummary,
    ProjectCostChange,
    ProjectDrilldown,
    RegressionDiff,
    RunwayInfo,
    SessionDetails,
    SessionDrilldown,
    SessionSpotlight,
    TimeSummary,
    TokenSplit,
    ToolCategoryEntry,
    ToolDailyPoint,
    ToolEfficiency,
    ToolUsageEntry,
    TopEntry,
    WasteEntry,
    WasteSummary,
    WorkRhythm,
)
from .sources import FILE_EDIT_TRACKING_SOURCES, source_label


def uses_recorded_cost(detail: SessionDetails) -> bool:
    """Whether a session's cost comes from the tool's own figure rather than an estimate.

    A recorded 0 is treated as no usable figure, so those sessions are estimated and must
    also be reported as unrated when the model has no published rate.
    """
    return detail.recorded_cost_usd is not None and detail.recorded_cost_usd > 0


def estimate_detail_cost(detail: SessionDetails, pricing: PricingConfig) -> float:
    if uses_recorded_cost(detail):
        return detail.recorded_cost_usd or 0.0
    rates, _ = pricing.rates_for(detail.session.source, detail.session.model)
    return rates.cost_for(detail.token_split())


def _project_labels(details: list[SessionDetails]) -> dict[str, str]:
    """Map full project keys to short, unambiguous display labels.

    A basename is used when it identifies one project, ``parent/name`` when two
    projects share a basename, and the full path when even the parent collides.
    """
    keys = sorted({detail.session.project_key for detail in details if detail.session.project_key})
    by_name: dict[str, list[str]] = defaultdict(list)
    for key in keys:
        by_name[Path(key).name or key].append(key)
    labels: dict[str, str] = {}
    for name, group in by_name.items():
        if len(group) == 1:
            labels[group[0]] = name
            continue
        by_parent: dict[str, list[str]] = defaultdict(list)
        for key in group:
            by_parent[Path(key).parent.name or str(Path(key).parent)].append(key)
        for parent, subgroup in by_parent.items():
            if len(subgroup) == 1:
                labels[subgroup[0]] = f"{parent}/{name}"
            else:
                for key in subgroup:
                    labels[key] = key
    return labels


def _project_label(detail: SessionDetails, labels: dict[str, str]) -> str:
    key = detail.session.project_key
    return labels.get(key) or detail.session.project_name or key


def filter_details_by_project(details: list[SessionDetails], project_name: str | None) -> list[SessionDetails]:
    if not project_name:
        return details
    lowered = project_name.lower()
    labels = _project_labels(details)
    target = next((key for key, label in labels.items() if label.lower() == lowered), None)
    if target is None:
        matches = [
            key
            for key in labels
            if (Path(key).name or key).lower() == lowered
        ]
        if len(matches) == 1:
            target = matches[0]
    if target is None:
        return [detail for detail in details if detail.session.project_name.lower() == lowered]
    return [detail for detail in details if detail.session.project_key == target]


def summarize_details(
    label: str,
    details: list[SessionDetails],
    pricing: PricingConfig | None = None,
    *,
    timezone: tzinfo | None = None,
) -> TimeSummary:
    pricing = pricing or PricingConfig()
    sessions_count = len(details)
    requests = 0
    input_tokens = 0
    output_tokens = 0
    cached_input_tokens = 0
    reasoning_output_tokens = 0
    total_tokens = 0
    estimated_cost_usd = 0.0
    largest_session_tokens = 0
    unrated_sessions = 0
    fresh_input = cached_read = cache_write = output = 0
    model_counter: Counter[str] = Counter()
    project_tokens: dict[str, int] = defaultdict(int)
    active_days: set[date] = set()
    for detail in details:
        requests += detail.request_count
        input_tokens += detail.input_tokens or 0
        output_tokens += detail.output_tokens or 0
        cached_input_tokens += detail.cached_input_tokens or 0
        reasoning_output_tokens += detail.reasoning_output_tokens or 0
        session_tokens = detail.effective_total_tokens()
        total_tokens += session_tokens
        largest_session_tokens = max(largest_session_tokens, session_tokens)
        project_tokens[detail.session.project_key or detail.session.project_name] += session_tokens
        active_days.add(local_date(detail.session.created_at, timezone))
        if detail.session.model:
            model_counter[detail.session.model] += 1
        part = detail.token_split()
        fresh_input += part.fresh_input
        cached_read += part.cached_read
        cache_write += part.cache_write
        output += part.output
        # One cost pass instead of three: before, the split, the estimate, and the
        # unrated tally each walked the session list and each re-derived the rate.
        if uses_recorded_cost(detail):
            estimated_cost_usd += detail.recorded_cost_usd or 0.0
            continue
        rates, is_fallback = pricing.rates_for(detail.session.source, detail.session.model)
        estimated_cost_usd += rates.cost_for(part)
        if is_fallback:
            unrated_sessions += 1
    top_model = model_counter.most_common(1)[0][0] if model_counter else None
    top1_pct, top3_pct = _project_concentration_from_totals(project_tokens)
    average_tokens_per_request = total_tokens / requests if requests else 0.0
    split = TokenSplit(fresh_input=fresh_input, cached_read=cached_read, cache_write=cache_write, output=output)
    cache_ratio = split.cache_ratio()
    requests_per_session = requests / sessions_count if sessions_count else 0.0
    session_durations = [detail.duration_minutes() for detail in details]
    session_totals = [detail.effective_total_tokens() for detail in details]
    session_requests = [detail.request_count for detail in details]
    total_duration_minutes = sum(session_durations)
    return TimeSummary(
        label=label,
        sessions=sessions_count,
        requests=requests,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cached_input_tokens=cached_input_tokens,
        reasoning_output_tokens=reasoning_output_tokens,
        total_tokens=total_tokens,
        estimated_cost_usd=round(estimated_cost_usd, 4),
        top_model=top_model,
        average_tokens_per_request=average_tokens_per_request,
        cache_ratio=cache_ratio,
        largest_session_tokens=largest_session_tokens,
        requests_per_session=requests_per_session,
        median_tokens_per_session=float(median(session_totals)) if session_totals else 0.0,
        median_requests_per_session=float(median(session_requests)) if session_requests else 0.0,
        average_session_duration_minutes=(total_duration_minutes / sessions_count) if sessions_count else 0.0,
        median_session_duration_minutes=float(median(session_durations)) if session_durations else 0.0,
        tokens_per_minute=(total_tokens / total_duration_minutes) if total_duration_minutes > 0 else 0.0,
        project_concentration_top1_pct=top1_pct,
        project_concentration_top3_pct=top3_pct,
        longest_active_streak_days=_streak_days(active_days),
        model_switching_rate=_model_switching_rate(details),
        fresh_input_tokens=split.fresh_input,
        cache_read_tokens=split.cached_read,
        cache_write_tokens=split.cache_write,
        unrated_sessions=unrated_sessions,
    )


def local_date(value: datetime, timezone: tzinfo | None) -> date:
    if timezone is not None and value.tzinfo is timezone:
        return value.date()
    return value.astimezone(timezone).date()


def summarize_source_breakdown_from_details(
    details: list[SessionDetails],
    pricing: PricingConfig | None = None,
    labels: dict[str, str] | None = None,
) -> list[BreakdownEntry]:
    pricing = pricing or PricingConfig()
    grouped: dict[str, list[SessionDetails]] = defaultdict(list)
    for detail in details:
        grouped[detail.session.source].append(detail)
    entries: list[BreakdownEntry] = []
    for source_key, source_details in grouped.items():
        label = (labels or {}).get(source_key, source_label(source_key))
        total_tokens = sum(detail.effective_total_tokens() for detail in source_details)
        entries.append(
            BreakdownEntry(
                name=label,
                sessions=len(source_details),
                requests=sum(detail.request_count for detail in source_details),
                total_tokens=total_tokens,
                estimated_cost_usd=round(sum(estimate_detail_cost(detail, pricing) for detail in source_details), 4),
            )
        )
    return sorted(entries, key=lambda entry: (-entry.total_tokens, entry.name))


def summarize_source_daily_from_details(
    details: list[SessionDetails],
    *,
    days: int,
    now: datetime | None = None,
    pricing: PricingConfig | None = None,
) -> list[ToolDailyPoint]:
    pricing = pricing or PricingConfig()
    current_time = now or datetime.now().astimezone()
    safe_days = max(days, 1)
    end_day = current_time.date()
    start_day = end_day - timedelta(days=safe_days - 1)
    buckets: dict[tuple[date, str], list[SessionDetails]] = defaultdict(list)
    for detail in details:
        day = local_date(detail.session.created_at, current_time.tzinfo)
        if start_day <= day <= end_day:
            buckets[(day, detail.session.source)].append(detail)
    points = []
    for (day, source_key), source_details in sorted(buckets.items()):
        points.append(
            ToolDailyPoint(
                day=day.isoformat()[:10],
                source=source_key,
                total_tokens=sum(detail.effective_total_tokens() for detail in source_details),
                estimated_cost_usd=round(sum(estimate_detail_cost(detail, pricing) for detail in source_details), 4),
            )
        )
    return points


def yearly_activity(details: list[SessionDetails], now: datetime) -> dict[str, tuple[int, int]]:
    """Sparse local session counts and token totals for the last 365 days."""
    activity: dict[str, tuple[int, int]] = {}
    for detail in details:
        day = local_date(detail.session.created_at, now.tzinfo)
        if 0 <= (now.date() - day).days < 365:
            key = day.isoformat()
            count, tokens = activity.get(key, (0, 0))
            activity[key] = count + 1, tokens + detail.effective_total_tokens()
    return activity


def compare_projects(details: list[SessionDetails], pricing: PricingConfig | None = None) -> list[dict[str, Any]]:
    pricing = pricing or PricingConfig()
    labels = _project_labels(details)
    grouped: dict[str, list[SessionDetails]] = defaultdict(list)
    for detail in details:
        grouped[detail.session.project_key or detail.session.project_name].append(detail)
    if len(grouped) < 2:
        return []
    rows = []
    for entry in _build_breakdown(grouped, pricing):
        edits = summarize_efficiency_from_details(grouped[entry.name], pricing=pricing)
        rows.append({
            "name": labels.get(entry.name, entry.name) or "Unknown project",
            "tokens": entry.total_tokens,
            "requests": entry.requests,
            "sessions": entry.sessions,
            "cost": entry.estimated_cost_usd,
            "editing": edits.editing_sessions if edits.tracked else None,
            "lines": edits.lines_changed if edits.tracked else None,
            "files": edits.files_touched if edits.tracked else None,
            "per_thousand": edits.cost_per_1k_lines,
            "partial": edits.tracked and bool(edits.untracked_sources),
        })
    return rows


def _project_entries_by_key(details: list[SessionDetails], pricing: PricingConfig) -> list[BreakdownEntry]:
    grouped: dict[str, list[SessionDetails]] = defaultdict(list)
    for detail in details:
        grouped[detail.session.project_key or detail.session.project_name].append(detail)
    return _build_breakdown(grouped, pricing)


def summarize_project_cost_change(
    current: list[SessionDetails], previous: list[SessionDetails], pricing: PricingConfig, net_change: float,
) -> ProjectCostChange | None:
    if not current or not previous or round(net_change, 2) == 0:
        return None
    now = {entry.name: entry for entry in _project_entries_by_key(current, pricing)}
    then = {entry.name: entry for entry in _project_entries_by_key(previous, pricing)}
    empty = BreakdownEntry("", 0, 0, 0, 0.0)
    # Rank by movement in the direction of the net change. A project can offset
    # another, so its own increase can exceed the dashboard's net increase.
    direction = 1 if net_change > 0 else -1

    def contribution(key: str) -> float:
        return direction * (now.get(key, empty).estimated_cost_usd - then.get(key, empty).estimated_cost_usd)

    key = max(sorted(now.keys() | then.keys()), key=contribution)
    if not key or round(contribution(key), 2) <= 0:
        return None
    label = _project_labels(current + previous).get(key, key)
    return ProjectCostChange(label, now.get(key, empty), then.get(key, empty))


def summarize_projects_from_details(
    details: list[SessionDetails],
    pricing: PricingConfig | None = None,
) -> list[BreakdownEntry]:
    labels = _project_labels(details)
    entries = _project_entries_by_key(details, pricing or PricingConfig())
    return [
        BreakdownEntry(
            name=labels.get(entry.name, entry.name),
            sessions=entry.sessions,
            requests=entry.requests,
            total_tokens=entry.total_tokens,
            estimated_cost_usd=entry.estimated_cost_usd,
        )
        for entry in entries
    ]


# One model registry for every source. A leading match wins over a suffix
# (for example, deepseek-r1-distill-llama is a DeepSeek model).
_MODEL_PREFIXES = (
    ("gpt-", "OpenAI", "OpenAI GPT"),
    ("chatgpt", "OpenAI", "OpenAI GPT"),
    ("codex", "OpenAI", "OpenAI Codex"),
    ("o1-", "OpenAI", "OpenAI o-series"),
    ("o3-", "OpenAI", "OpenAI o-series"),
    ("o4-", "OpenAI", "OpenAI o-series"),
    ("claude", "Anthropic", "Claude"),
    ("gemini", "Google", "Gemini"),
    ("gemma", "Google", "Gemma"),
    ("llama", "Meta", "Llama"),
    ("mistral", "Mistral", "Mistral"),
    ("mixtral", "Mistral", "Mixtral"),
    ("deepseek", "DeepSeek", "DeepSeek"),
    ("qwen", "Alibaba", "Qwen"),
    ("grok", "xAI", "Grok"),
)


def _model_identity(model: str | None) -> tuple[str, str] | None:
    if not model:
        return None
    bare = model.rsplit("/", 1)[-1].strip().lower()
    for prefix, vendor, family in _MODEL_PREFIXES:
        if bare.startswith(prefix) or bare == prefix.removesuffix("-"):
            return vendor, family
    for prefix, vendor, family in _MODEL_PREFIXES:
        if f"-{prefix}" in bare:
            return vendor, family
    return None


def model_family(model: str | None) -> str:
    """A provider or a router alone cannot establish which model ran."""
    identity = _model_identity(model)
    return identity[1] if identity else "Unknown"


_UNIDENTIFIED_VENDOR = "Unidentified"

# Public label, so the renderer can recognise the bucket without duplicating the string.
UNIDENTIFIED_VENDOR_LABEL = _UNIDENTIFIED_VENDOR

_KNOWN_VENDOR_NAMES: dict[str, str] = {
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "google": "Google",
    "gemini": "Google",
    "meta": "Meta",
    "mistral": "Mistral",
    "deepseek": "DeepSeek",
    "alibaba": "Alibaba",
    "xai": "xAI",
    "azure": "Azure",
    "bedrock": "Bedrock",
    "vertex": "Vertex",
}


def model_vendor(model: str | None, provider: str | None = None) -> str:
    """Resolve the billing vendor behind a model name.

    ``SessionRecord.model_provider`` cannot be grouped on directly: Codex records
    the real vendor (``openai``), but the OpenCode and Hermes sources record their
    own CLI name there instead (``opencode``, ``hermes``), and those two may route to
    any vendor underneath. Grouping on that field would answer "which CLI" while
    claiming to answer "which vendor".

    So the model name decides, with any ``vendor/`` prefix stripped first, because
    Hermes and Claude Code write ``anthropic/claude-opus-4.6`` where Codex writes a
    bare ``gpt-5.4``. The recorded provider is only a fallback for names no keyword
    claims, which keeps unknown aliases attributed to something rather than dropped.

    Some tools record an internal codename rather than a model name at all (this
    machine's OpenCode sessions all read ``big-pickle``), and no keyword can resolve
    that. Those land in "Unidentified" rather than being guessed at, which is the
    same honest bucket the pricing fallback already uses for those sessions.
    """
    identity = _model_identity(model)
    if identity:
        return identity[0]
    if provider:
        # A router or CLI name is not a vendor, so it is only used when it already
        # looks like one; otherwise the model name remains the honest answer.
        normalized = provider.strip().lower()
        if normalized in _KNOWN_VENDOR_NAMES:
            return _KNOWN_VENDOR_NAMES[normalized]
    return _UNIDENTIFIED_VENDOR


def summarize_providers_from_details(
    details: list[SessionDetails],
    pricing: PricingConfig | None = None,
) -> list[BreakdownEntry]:
    """Group spend by billing vendor, which is the question a bill actually asks."""
    pricing = pricing or PricingConfig()
    grouped: dict[str, list[SessionDetails]] = defaultdict(list)
    for detail in details:
        grouped[model_vendor(detail.session.model, detail.session.model_provider)].append(detail)
    return _build_breakdown(grouped, pricing)


DEFAULT_IDLE_BRANCH_DAYS = 14


def summarize_branches_from_details(
    details: list[SessionDetails],
    *,
    pricing: PricingConfig | None = None,
    now: datetime | None = None,
    limit: int = 8,
    idle_days: int = DEFAULT_IDLE_BRANCH_DAYS,
) -> BranchSummary:
    """Break spend down by branch, and surface the branches that went quiet.

    Projects are the natural unit for a dashboard but they are too coarse to answer
    "where did the money go": every branch of a repository lands in one project
    number, so work that was abandoned and work that shipped look identical. This
    groups by repository *and* branch, because a branch name is only unique inside
    its own checkout.

    A branch is idle once nothing has touched it for ``idle_days``. That is the
    point of the panel: a branch that consumed tokens and then stopped is work that
    was paid for and never finished, which no other panel can see.
    """
    pricing = pricing or PricingConfig()
    current_time = now or datetime.now().astimezone()
    tracked = [detail for detail in details if detail.session.git_branch]
    if not tracked:
        return BranchSummary(
            branches=[],
            tracked_sessions=0,
            total_sessions=len(details),
            idle_branches=[],
            supported=False,
        )

    grouped: dict[tuple[str, str], list[SessionDetails]] = defaultdict(list)
    labels = _project_labels(tracked)
    for detail in tracked:
        grouped[(detail.session.project_key or detail.session.project_name, detail.session.git_branch or "")].append(detail)

    branches: list[BranchActivity] = []
    for (project_key, branch_name), branch_details in grouped.items():
        project_name = labels.get(project_key, branch_details[0].session.project_name or project_key)
        last_at = max(detail.session.updated_at for detail in branch_details)
        first_at = min(detail.session.created_at for detail in branch_details)
        idle = max((current_time - last_at).days, 0)
        branches.append(
            BranchActivity(
                name=branch_name,
                project_name=project_name,
                sessions=len(branch_details),
                requests=sum(detail.request_count for detail in branch_details),
                total_tokens=sum(detail.effective_total_tokens() for detail in branch_details),
                estimated_cost_usd=round(
                    sum(estimate_detail_cost(detail, pricing) for detail in branch_details), 4
                ),
                first_at=first_at,
                last_at=last_at,
                idle_days=idle,
            )
        )

    # Ranked by cost, because "where did the money go" is a cost question. Ties fall
    # back to recency so the ordering is stable between runs.
    branches.sort(key=lambda branch: (-branch.estimated_cost_usd, -branch.last_at.timestamp(), branch.name))
    idle_branches = sorted(
        (branch for branch in branches if branch.idle_days >= max(idle_days, 0)),
        key=lambda branch: (-branch.estimated_cost_usd, branch.name),
    )
    return BranchSummary(
        branches=branches[: max(limit, 0)],
        tracked_sessions=len(tracked),
        total_sessions=len(details),
        idle_branches=idle_branches[: max(limit, 0)],
        supported=True,
    )


def summarize_branch_takeaways(branches: BranchSummary | None) -> list[str]:
    if branches is None or not branches.supported or not branches.branches:
        return []
    lines: list[str] = []
    if branches.idle_branches:
        # Labelled with the repository, because two projects can each have a "main"
        # and listing bare branch names would name the same thing twice.
        names = ", ".join(branch.label for branch in branches.idle_branches[:2])
        extra = len(branches.idle_branches) - 2
        suffix = f", and {extra} more" if extra > 0 else ""
        lines.append(
            f"{len(branches.idle_branches)} branch"
            f"{'es' if len(branches.idle_branches) != 1 else ''} went quiet after costing "
            f"${branches.idle_cost_usd:.2f} ({names}{suffix})."
        )
    longest = max(branches.branches, key=lambda branch: branch.sessions, default=None)
    if longest and longest.sessions >= 3:
        lines.append(
            f"{longest.label} took {longest.sessions} sessions at "
            f"{longest.tokens_per_session:,.0f} tokens each."
        )
    return lines


def summarize_project_drilldowns_from_details(
    details: list[SessionDetails],
    *,
    days: int,
    now: datetime | None = None,
    pricing: PricingConfig | None = None,
    limit: int = 5,
) -> list[ProjectDrilldown]:
    pricing = pricing or PricingConfig()
    current_time = now or datetime.now().astimezone()
    project_entries = summarize_projects_from_details(details, pricing)[: max(limit, 0)]
    drilldowns: list[ProjectDrilldown] = []
    for entry in project_entries:
        project_details = filter_details_by_project(details, entry.name)
        summary = summarize_details(entry.name, project_details, pricing, timezone=current_time.tzinfo)
        insights = summarize_insights_from_details(project_details, pricing=pricing, month=summary, now=current_time)
        drilldowns.append(
            ProjectDrilldown(
                name=entry.name,
                summary=summary,
                top_sessions=summarize_top_sessions_from_details(project_details, pricing, limit=5),
                history=summarize_history_from_details(project_details, pricing, limit=5),
                daily_points=summarize_daily_from_details(project_details, days=max(days, 1), now=current_time, pricing=pricing),
                activity_heatmap=summarize_activity_heatmap_from_details(project_details, timezone=current_time.tzinfo),
                insights=insights,
                takeaways=summarize_takeaways(summary=summary, insights=insights, max_items=3, scope_label=entry.name),
                file_impact=summarize_files_from_details(project_details, limit=10),
                sessions=summarize_session_drilldowns_from_details(project_details, pricing, limit=5),
            )
        )
    return drilldowns


def summarize_efficiency_takeaways(efficiency: "EfficiencySummary | None") -> list[str]:
    """The efficiency findings worth stating in a sentence.

    Only measured facts, and only when the window has tracked edits to measure.
    Every figure here is joined from the same sessions that produced the spend, so
    these rank alongside the tool-behavior and branch facts rather than behind the
    heuristic cost advice.
    """
    if efficiency is None or not efficiency.tracked:
        return []
    lines: list[str] = []
    if efficiency.cost_per_1k_lines is not None:
        lines.append(
            f"Spend worked out to ${efficiency.cost_per_1k_lines:,.2f} per 1k lines changed "
            f"across {efficiency.files_touched:,} file{'s' if efficiency.files_touched != 1 else ''}."
        )
    share = efficiency.read_only_cost_share
    if share is not None and share >= 0.25 and efficiency.read_only_cost_usd > 0:
        lines.append(
            f"{_fmt_ratio_pct(share)} of tracked spend "
            f"(${efficiency.read_only_cost_usd:,.2f}) went to "
            f"{efficiency.read_only_sessions} session{'s' if efficiency.read_only_sessions != 1 else ''} "
            "that changed no files."
        )
    if efficiency.rework_ratio is not None and efficiency.rework_ratio >= 0.5:
        lines.append(
            f"Rework is high: {efficiency.deletions:,} lines removed against "
            f"{efficiency.insertions:,} added, and {efficiency.churn_files} file"
            f"{'s' if efficiency.churn_files != 1 else ''} ended up smaller than they started."
        )
    return lines


def summarize_takeaways(
    *,
    summary: TimeSummary,
    insights: InsightReport,
    comparison: CompareReport | None = None,
    costs: CostSummary | None = None,
    file_impact: list[FileImpactEntry] | None = None,
    behavior: BehaviorSummary | None = None,
    branches: BranchSummary | None = None,
    efficiency: "EfficiencySummary | None" = None,
    max_items: int = 4,
    scope_label: str | None = None,
) -> list[str]:
    takeaways: list[str] = []
    if comparison and comparison.total_tokens_delta_pct is not None:
        direction = "up" if comparison.total_tokens_delta_pct >= 0 else "down"
        takeaways.append(
            f"Usage moved {direction} {abs(comparison.total_tokens_delta_pct):.1f}% versus {comparison.previous.label}."
        )
    if file_impact:
        edited_files = len(file_impact)
        added_lines = sum(entry.insertions for entry in file_impact)
        removed_lines = sum(entry.deletions for entry in file_impact)
        takeaways.append(
            f"File work touched {edited_files} file{'s' if edited_files != 1 else ''}, adding {added_lines:,} lines and removing {removed_lines:,} lines."
        )
    if summary.project_concentration_top1_pct is not None and summary.project_concentration_top1_pct >= 0.6:
        takeaways.append(
            f"Work is concentrated: the top project accounts for {_fmt_ratio_pct(summary.project_concentration_top1_pct)} of tokens."
        )
    if summary.longest_active_streak_days >= 3:
        takeaways.append(f"Active streak reached {summary.longest_active_streak_days} days.")
    if summary.average_tokens_per_request >= 25_000:
        takeaways.append(f"Average request size is high at {summary.average_tokens_per_request:,.0f} tokens.")
    if summary.cache_ratio is not None and summary.cache_ratio < 0.25:
        takeaways.append(f"Cache reuse is low at {_fmt_ratio_pct(summary.cache_ratio)}.")
    if costs and costs.projected_monthly_cost_usd > summary.estimated_cost_usd and summary.estimated_cost_usd > 0:
        takeaways.append(f"Current pace projects to ${costs.projected_monthly_cost_usd:.2f} for the month.")
    if insights.anomalies:
        takeaways.append(insights.anomalies[0] + ".")
    behavior_lines = summarize_behavior_takeaways(behavior)
    branch_lines = summarize_branch_takeaways(branches)
    efficiency_lines = summarize_efficiency_takeaways(efficiency)
    preferred = _interleave(efficiency_lines, behavior_lines, branch_lines)
    if preferred:
        # Measured facts about what was actually done outrank the heuristic cost
        # advice, so they take the tail of the list and the advice is trimmed to
        # whatever room is left. The room is clamped at zero because when the
        # measured lines outnumber the slots on their own, a negative bound would
        # slice from the end and hand the whole budget back to the advice, dropping
        # exactly the lines this is meant to promote.
        room = max(max_items, 1) - len(preferred)
        takeaways = takeaways[: max(room, 0)] + preferred
    if not takeaways:
        label = scope_label or summary.label
        takeaways.append(f"{label.title()} usage looks balanced with no obvious warning patterns.")
    return takeaways[: max(max_items, 1)]


def _interleave(*groups: list[str]) -> list[str]:
    """Round-robin the groups so a long first group cannot crowd out the rest.

    Tool behavior and branch facts are both measured, and either can be the more
    interesting one on a given day. Appending them in order would let whichever
    came first fill every slot, so they alternate instead and both stay visible.
    """
    result: list[str] = []
    for index in range(max((len(group) for group in groups), default=0)):
        for group in groups:
            if index < len(group):
                result.append(group[index])
    return result


def summarize_badges(
    *,
    summary: TimeSummary,
    daily_points: list[DailyPoint],
    activity_heatmap: list[HeatmapCell],
) -> list[DashboardBadge]:
    badges: list[DashboardBadge] = []
    if summary.top_model:
        badges.append(DashboardBadge(label="Top model", value=summary.top_model))
    busiest_day = max(daily_points, key=lambda point: point.total_tokens, default=None)
    if busiest_day and busiest_day.total_tokens > 0:
        badges.append(DashboardBadge(label="Busiest day", value=f"{busiest_day.day[5:]}"))
    peak_cell = max(activity_heatmap, key=lambda cell: cell.total_tokens, default=None)
    if peak_cell and peak_cell.total_tokens > 0:
        weekday = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][peak_cell.weekday]
        badges.append(DashboardBadge(label="Peak hour", value=f"{weekday} {peak_cell.hour:02d}:00"))
    if summary.longest_active_streak_days > 0:
        badges.append(DashboardBadge(label="Streak", value=f"{summary.longest_active_streak_days} day{'s' if summary.longest_active_streak_days != 1 else ''}"))
    return badges[:4]


def summarize_expensive_session(
    details: list[SessionDetails],
    pricing: PricingConfig | None = None,
) -> SessionSpotlight | None:
    pricing = pricing or PricingConfig()
    if not details:
        return None
    most_expensive = max(details, key=lambda detail: estimate_detail_cost(detail, pricing))
    labels = _project_labels(details)
    return SessionSpotlight(
        project_name=_project_label(most_expensive, labels),
        model=most_expensive.session.model,
        total_tokens=most_expensive.effective_total_tokens(),
        requests=most_expensive.request_count,
        estimated_cost_usd=estimate_detail_cost(most_expensive, pricing),
    )


def summarize_work_rhythm(
    daily_points: list[DailyPoint],
    activity_heatmap: list[HeatmapCell],
    *,
    scope_phrase: str = "your agents",
) -> WorkRhythm:
    active_days = [point for point in daily_points if point.total_tokens > 0]
    if not active_days or not activity_heatmap:
        return WorkRhythm(
            headline="Still learning your rhythm.",
            detail=f"Use {scope_phrase} across a few days and times to unlock a clearer work pattern summary.",
            peak_day=None,
            peak_hour=None,
        )
    weekday_totals: dict[int, int] = defaultdict(int)
    hour_totals: dict[int, int] = defaultdict(int)
    active_weekdays = set()
    for cell in activity_heatmap:
        if cell.total_tokens <= 0:
            continue
        weekday_totals[cell.weekday] += cell.total_tokens
        hour_totals[cell.hour] += cell.total_tokens
        active_weekdays.add(cell.weekday)
    peak_weekday = max(weekday_totals, key=lambda key: weekday_totals[key], default=None)
    peak_hour = max(hour_totals, key=lambda key: hour_totals[key], default=None)
    weekday_name = (
        ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][peak_weekday]
        if peak_weekday is not None
        else None
    )
    hour_label = _fmt_hour(peak_hour) if peak_hour is not None else None
    if len(active_weekdays) <= 2:
        cadence = "clustered into a few focused days"
    elif len(active_weekdays) >= 5:
        cadence = "spread across most of the week"
    else:
        cadence = "centered on a mid-week rhythm"
    if weekday_name and hour_label:
        detail = f"Your strongest weekday is {weekday_name}, and the busiest hour overall lands around {hour_label}."
    elif weekday_name:
        detail = f"Your strongest weekday is {weekday_name}."
    else:
        detail = f"Use {scope_phrase} across a few more sessions to unlock a clearer work pattern summary."
    return WorkRhythm(
        headline=f"Your work is {cadence}.",
        detail=detail,
        peak_day=weekday_name,
        peak_hour=hour_label,
    )


def summarize_history_from_details(
    details: list[SessionDetails],
    pricing: PricingConfig | None = None,
    limit: int = 10,
) -> list[HistoryEntry]:
    pricing = pricing or PricingConfig()
    ordered = sorted(
        details,
        key=lambda detail: detail.session.updated_at,
        reverse=True,
    )
    history: list[HistoryEntry] = []
    labels = _project_labels(details)
    for detail in ordered[:limit]:
        history.append(
            HistoryEntry(
                session_id=detail.session.session_id,
                project_name=_project_label(detail, labels),
                model=detail.session.model,
                updated_at=detail.session.updated_at,
                total_tokens=detail.effective_total_tokens(),
                requests=detail.request_count,
                estimated_cost_usd=estimate_detail_cost(detail, pricing),
            )
        )
    return history


def summarize_daily_from_details(
    details: list[SessionDetails],
    *,
    days: int,
    now: datetime | None = None,
    pricing: PricingConfig | None = None,
) -> list[DailyPoint]:
    current_time = now or datetime.now().astimezone()
    safe_days = max(days, 1)
    pricing = pricing or PricingConfig()
    day_map: dict[date, list[SessionDetails]] = defaultdict(list)
    for detail in details:
        day_map[local_date(detail.session.created_at, current_time.tzinfo)].append(detail)

    points: list[DailyPoint] = []
    for offset in range(safe_days):
        current_day = current_time.date() - timedelta(days=safe_days - 1 - offset)
        day_details = day_map.get(current_day, [])
        summary = summarize_details(
            current_day.isoformat(), day_details, pricing, timezone=current_time.tzinfo
        )
        points.append(
            DailyPoint(
                day=current_day.isoformat(),
                total_tokens=summary.total_tokens,
                sessions=summary.sessions,
                requests=summary.requests,
                estimated_cost_usd=summary.estimated_cost_usd,
            )
        )
    return points


def summarize_compare_from_details(
    current_details: list[SessionDetails],
    previous_details: list[SessionDetails],
    *,
    current_label: str,
    previous_label: str,
    pricing: PricingConfig | None = None,
    current_summary: TimeSummary | None = None,
    timezone: tzinfo | None = None,
) -> CompareReport:
    pricing = pricing or PricingConfig()
    current_summary = current_summary or summarize_details(
        current_label, current_details, pricing, timezone=timezone
    )
    previous_summary = summarize_details(previous_label, previous_details, pricing, timezone=timezone)
    total_tokens_delta = current_summary.total_tokens - previous_summary.total_tokens
    total_tokens_delta_pct = None
    if previous_summary.total_tokens:
        total_tokens_delta_pct = (total_tokens_delta / previous_summary.total_tokens) * 100.0
    return CompareReport(
        current=current_summary,
        previous=previous_summary,
        total_tokens_delta=total_tokens_delta,
        total_tokens_delta_pct=total_tokens_delta_pct,
        requests_delta=current_summary.requests - previous_summary.requests,
        cost_delta_usd=round(current_summary.estimated_cost_usd - previous_summary.estimated_cost_usd, 4),
    )


def summarize_costs_from_details(
    details: list[SessionDetails],
    *,
    pricing: PricingConfig | None = None,
    today: TimeSummary | None = None,
    week: TimeSummary | None = None,
    month: TimeSummary | None = None,
    calendar_month: TimeSummary | None = None,
    now: datetime | None = None,
) -> CostSummary:
    current_time = now or datetime.now().astimezone()
    pricing = pricing or PricingConfig()
    today = today or summarize_details("today", details, pricing)
    week = week or summarize_details("week", details, pricing)
    month = month or summarize_details("month", details, pricing)
    month_start = current_time.date() - timedelta(days=29)
    active_days = {
        local_date(detail.session.created_at, current_time.tzinfo)
        for detail in details
        if month_start <= local_date(detail.session.created_at, current_time.tzinfo) <= current_time.date()
    }
    highest_session_cost_usd = max(
        (estimate_detail_cost(detail, pricing) for detail in details),
        default=0.0,
    )
    projected_monthly = month.estimated_cost_usd
    if active_days and month.estimated_cost_usd:
        projected_monthly = round((month.estimated_cost_usd / len(active_days)) * 30, 4)
    return CostSummary(
        today_cost_usd=today.estimated_cost_usd,
        week_cost_usd=week.estimated_cost_usd,
        month_cost_usd=month.estimated_cost_usd,
        projected_monthly_cost_usd=projected_monthly,
        highest_session_cost_usd=highest_session_cost_usd,
        calendar_month_cost_usd=(calendar_month or month).estimated_cost_usd,
    )


def summarize_insights_from_details(
    details: list[SessionDetails],
    *,
    pricing: PricingConfig | None = None,
    month: TimeSummary | None = None,
    now: datetime | None = None,
) -> InsightReport:
    pricing = pricing or PricingConfig()
    month = month or summarize_details("month", details, pricing)
    large_session_threshold = 100_000
    large_session_count = sum(1 for detail in details if detail.effective_total_tokens() >= large_session_threshold)
    cache_ratio = month.cache_ratio
    possible_savings_usd = 0.0
    suggestion = "Usage looks balanced."
    anomalies: list[str] = []
    recommendations: list[str] = []
    highest_session_tokens = month.largest_session_tokens
    if details:
        session_totals = sorted((detail.effective_total_tokens() for detail in details), reverse=True)
        total_tokens = sum(session_totals)
        if total_tokens and session_totals[0] / total_tokens >= 0.6:
            anomalies.append("Heavy cost concentration in one session")
            recommendations.append("Split exploratory work into smaller sessions.")
        if len(session_totals) >= 2 and session_totals[0] >= session_totals[1] * 3:
            anomalies.append("Sudden usage spike relative to your other sessions")
            recommendations.append("Review the largest session and reset context earlier.")
    if highest_session_tokens >= 1_000_000:
        anomalies.append("Oversized session detected")
        recommendations.append("Break implementation and research into separate runs.")
    if cache_ratio is not None and cache_ratio < 0.25:
        possible_savings_usd = round(month.estimated_cost_usd * 0.15, 2)
        suggestion = "Cache reuse is low. Reuse context or break work into steadier sessions."
        anomalies.append("Low cache efficiency")
        recommendations.append("Reuse context and avoid restarting similar prompts.")
    elif month.average_tokens_per_request > 50_000:
        possible_savings_usd = round(month.estimated_cost_usd * 0.1, 2)
        suggestion = "Requests are very large. Reset context more aggressively between tasks."
        anomalies.append("Requests are unusually large")
        recommendations.append("Trim prompts and summarize progress between tasks.")
    elif large_session_count > 0:
        possible_savings_usd = round(month.estimated_cost_usd * 0.05, 2)
        suggestion = "Large sessions detected. Consider shorter task-focused runs."
        recommendations.append("Use shorter, task-focused sessions.")

    ineffective_rewrites = sum(
        detail.compression_ineffective_count or 0 for detail in details
    )
    if ineffective_rewrites:
        anomalies.append("Context rewrites that did not shrink sessions")
        recommendations.append(
            f"{ineffective_rewrites} context rewrite{'s' if ineffective_rewrites != 1 else ''} "
            "cost tokens without shrinking a session; clear context before it grows instead."
        )

    if not recommendations:
        recommendations.append("Current usage patterns look healthy.")

    return InsightReport(
        average_tokens_per_request=month.average_tokens_per_request,
        cache_ratio=cache_ratio,
        large_session_count=large_session_count,
        possible_savings_usd=possible_savings_usd,
        largest_session_tokens=month.largest_session_tokens,
        suggestion=suggestion,
        anomalies=anomalies,
        recommendations=recommendations,
    )


def summarize_wrapped_records(details: list[SessionDetails], now: datetime) -> dict[str, Any]:
    """Use the complete history, independent of the dashboard trend horizon."""
    daily: Counter[date] = Counter()
    agents: Counter[str] = Counter()
    families: Counter[str] = Counter()
    timestamps: list[int] = []
    models: Counter[str] = Counter()
    for detail in details:
        day = local_date(detail.session.created_at, now.tzinfo)
        tokens = detail.effective_total_tokens()
        daily[day] += tokens
        if tokens > 0:
            agents[source_label(detail.session.source)] += tokens
            for model, count in detail.model_tokens or ((detail.session.model, tokens),):
                if count > 0:
                    families[model_family(model)] += count
        if detail.session.model:
            models[detail.session.model] += 1
        timestamps.extend(stamp for stamp in detail.request_times if stamp is not None)

    timestamps.sort()
    left = busiest = 0
    for right, stamp in enumerate(timestamps):
        while stamp - timestamps[left] >= 3600:
            left += 1
        busiest = max(busiest, right - left + 1)

    best = max(daily, key=lambda day: (daily[day], day), default=None)
    return {
        "agents": [
            {"label": label, "tokens": tokens}
            for label, tokens in sorted(agents.items(), key=lambda item: (-item[1], item[0]))
        ],
        "families": [{"name": name, "tokens": count} for name, count in families.most_common()],
        "t3Linked": sum(d.t3_linked for d in details),
        "bestDay": best.isoformat() if best else "",
        "bestDayTokens": daily[best] if best else 0,
        "activeDays": len(daily),
        "recentDays": [daily[now.date() - timedelta(days=i)] for i in range(83, -1, -1)],
        "maxRequests": max((d.request_count for d in details), default=0),
        "requestsPerHour": busiest,
        "projects": len({d.session.project_key for d in details}),
        "favoriteModel": models.most_common(1)[0][0] if models else "",
        "favoritePercent": round(100 * max(models.values()) / sum(models.values())) if models else 0,
    }


def summarize_activity_heatmap_from_details(
    details: list[SessionDetails],
    *,
    timezone: tzinfo | None,
) -> list[HeatmapCell]:
    buckets: dict[tuple[int, int], dict[str, int]] = defaultdict(lambda: {"session_count": 0, "total_tokens": 0})
    for detail in details:
        started = detail.started_at or detail.session.created_at
        local_started = started.astimezone(timezone or started.astimezone().tzinfo)
        key = (local_started.weekday(), local_started.hour)
        buckets[key]["session_count"] += 1
        buckets[key]["total_tokens"] += detail.effective_total_tokens()
    return [
        HeatmapCell(
            weekday=weekday,
            hour=hour,
            session_count=bucket["session_count"],
            total_tokens=bucket["total_tokens"],
        )
        for (weekday, hour), bucket in sorted(buckets.items())
    ]


def summarize_top_sessions_from_details(
    details: list[SessionDetails],
    pricing: PricingConfig | None = None,
    limit: int = 5,
    project_name: str | None = None,
) -> list[TopEntry]:
    pricing = pricing or PricingConfig()
    filtered = filter_details_by_project(details, project_name)
    ordered = sorted(filtered, key=lambda detail: detail.effective_total_tokens(), reverse=True)
    labels = _project_labels(filtered)
    return [
        TopEntry(
            session_id=detail.session.session_id,
            project_name=_project_label(detail, labels),
            model=detail.session.model,
            total_tokens=detail.effective_total_tokens(),
            requests=detail.request_count,
            estimated_cost_usd=estimate_detail_cost(detail, pricing),
        )
        for detail in ordered[:limit]
    ]


def summarize_session_drilldowns_from_details(
    details: list[SessionDetails],
    pricing: PricingConfig,
    limit: int = 5,
) -> list[SessionDrilldown]:
    """The most expensive sessions, opened up to the tools and files behind them.

    Pairs with the top-sessions table: same ordering, and as much of the session
    as the sources record. A session with no recorded tools (or no file edits) has
    empty lists here rather than invented rows, so the expandable row only shows
    what a source actually keeps.
    """
    ordered = sorted(details, key=lambda detail: detail.effective_total_tokens(), reverse=True)
    drilldowns: list[SessionDrilldown] = []
    labels = _project_labels(details)
    for detail in ordered[: max(limit, 0)]:
        tool_counts: Counter[str] = Counter()
        tool_errors: Counter[str] = Counter()
        tool_durations: Counter[str] = Counter()
        tool_categories: dict[str, str] = {}
        for call in detail.tool_calls:
            tool_counts[call.name] += 1
            tool_categories.setdefault(call.name, call.category)
            if call.is_error:
                tool_errors[call.name] += 1
            if call.duration_ms is not None:
                tool_durations[call.name] += call.duration_ms
        tools = [
            ToolUsageEntry(
                name=name,
                category=tool_categories.get(name, TOOL_CATEGORY_OTHER),
                calls=count,
                errors=tool_errors[name],
                total_duration_ms=tool_durations[name],
            )
            for name, count in tool_counts.most_common()
        ]
        drilldowns.append(
            SessionDrilldown(
                session_id=detail.session.session_id,
                project_name=_project_label(detail, labels),
                branch=detail.session.git_branch,
                model=detail.session.model,
                model_provider=detail.session.model_provider,
                created_at=detail.session.created_at,
                updated_at=detail.session.updated_at,
                requests=detail.request_count,
                total_tokens=detail.effective_total_tokens(),
                estimated_cost_usd=estimate_detail_cost(detail, pricing),
                token_split=detail.token_split(),
                tools=tools,
                file_edits=list(detail.file_edits),
                compression_ineffective_count=detail.compression_ineffective_count,
                opencode_summary=detail.opencode_summary,
            )
        )
    return drilldowns


def summarize_files_from_details(
    details: list[SessionDetails],
    limit: int = 10,
) -> list[FileImpactEntry]:
    grouped: dict[str, dict] = defaultdict(
        lambda: {
            "edits": 0,
            "sessions": set(),
            "insertions": 0,
            "deletions": 0,
            "created": 0,
            "updated": 0,
            "deleted": 0,
        }
    )
    for detail in details:
        for edit in detail.file_edits:
            bucket = grouped[edit.path]
            bucket["edits"] += 1
            bucket["sessions"].add(detail.session.session_id)
            bucket["insertions"] += edit.insertions
            bucket["deletions"] += edit.deletions
            # Counted rather than indexed, so a new action name from a source that
            # adds one later cannot raise out of the main window-building path and
            # take the whole dashboard down. The created/updated/deleted columns
            # stay exactly as they are; an unrecognized action simply appears in
            # none of them, which is visible as a lower total rather than a crash.
            bucket[edit.action] = bucket.get(edit.action, 0) + 1
    entries = [
        FileImpactEntry(
            path=path,
            edits=bucket["edits"],
            sessions=len(bucket["sessions"]),
            insertions=bucket["insertions"],
            deletions=bucket["deletions"],
            created=bucket["created"],
            updated=bucket["updated"],
            deleted=bucket["deleted"],
        )
        for path, bucket in grouped.items()
    ]
    entries.sort(key=lambda entry: (-entry.edits, -(entry.insertions + entry.deletions), entry.path))
    return entries[: max(limit, 0)]


def summarize_efficiency_from_details(
    details: list[SessionDetails],
    *,
    pricing: PricingConfig | None = None,
) -> EfficiencySummary:
    """Join a window's spend to the file edits recorded in the same sessions.

    The window is split by whether a source records file edits at all, and the
    per-line figures are computed from the tracked half only. Including an
    untracked source's spend in the numerator would inflate every ratio while
    contributing no lines to the denominator, and counting its sessions as
    read-only would report a discovery rather than a gap in the data.
    """
    pricing = pricing or PricingConfig()
    tracked = [detail for detail in details if detail.session.source in FILE_EDIT_TRACKING_SOURCES]
    untracked = [detail for detail in details if detail.session.source not in FILE_EDIT_TRACKING_SOURCES]
    untracked_sources = tuple(sorted({source_label(detail.session.source) for detail in untracked}))

    per_file: dict[str, list[Any]] = defaultdict(lambda: [0, 0, 0, set()])
    for detail in tracked:
        for edit in detail.file_edits:
            bucket = per_file[edit.path]
            bucket[0] += edit.insertions
            bucket[1] += edit.deletions
            bucket[2] += 1
            bucket[3].add(detail.session.session_id)

    insertions = sum(bucket[0] for bucket in per_file.values())
    deletions = sum(bucket[1] for bucket in per_file.values())
    lines_changed = insertions + deletions
    files_touched = sum(1 for bucket in per_file.values() if bucket[0] or bucket[1])

    editing: list[SessionDetails] = []
    read_only: list[SessionDetails] = []
    for detail in tracked:
        if any(edit.insertions or edit.deletions for edit in detail.file_edits):
            editing.append(detail)
        else:
            read_only.append(detail)

    tracked_cost = sum(estimate_detail_cost(detail, pricing) for detail in tracked)
    untracked_cost = sum(estimate_detail_cost(detail, pricing) for detail in untracked)
    read_only_cost = sum(estimate_detail_cost(detail, pricing) for detail in read_only)

    return EfficiencySummary(
        tracked=bool(tracked),
        untracked_sources=untracked_sources,
        tracked_cost_usd=tracked_cost,
        untracked_cost_usd=untracked_cost,
        read_only_cost_usd=read_only_cost,
        editing_sessions=len(editing),
        read_only_sessions=len(read_only),
        lines_changed=lines_changed,
        insertions=insertions,
        deletions=deletions,
        files_touched=files_touched,
        cost_per_1k_lines=tracked_cost / (lines_changed / 1000) if lines_changed else None,
        cost_per_file=tracked_cost / files_touched if files_touched else None,
        cost_per_editing_session=tracked_cost / len(editing) if editing else None,
        rework_ratio=deletions / insertions if insertions else None,
        # A file that lost more lines than it gained across the window is one the
        # agent kept taking apart, which is the shape of work that never converges.
        churn_files=sum(1 for bucket in per_file.values() if bucket[1] > bucket[0]),
        hotspots=_churn_hotspots(per_file),
    )


def _churn_hotspots(per_file: dict[str, list], limit: int = 8) -> list[ChurnEntry]:
    """Files that resisted settling, across every project in the window.

    Ranked by how many separate sessions rewrote the file, because a file touched
    by many sessions is one the agent keeps returning to. Files the window left
    smaller than it found them are promoted ahead of equally-busy files that grew,
    since net shrinkage is the stronger sign the work did not converge.
    """
    entries = [
        ChurnEntry(
            path=path,
            sessions=len(bucket[3]),
            edits=bucket[2],
            insertions=bucket[0],
            deletions=bucket[1],
        )
        for path, bucket in per_file.items()
    ]
    # A single-session file is just a file that was edited, not one that resisted
    # anything, so it is only eligible when it ended up smaller than it started.
    entries = [entry for entry in entries if entry.sessions > 1 or entry.net_lines < 0]
    entries.sort(key=lambda entry: (-entry.sessions, entry.net_lines, -entry.edits, entry.path))
    return entries[: max(limit, 0)]


def summarize_tool_efficiency_from_details(
    details: list[SessionDetails],
    *,
    pricing: PricingConfig | None = None,
) -> list[ToolEfficiency]:
    """Per-tool spend against per-tool work, for answering "which one is worth it".

    Every tool appears, including the ones that record no file edits, so the reader
    sees the whole spend. The ones that cannot be measured carry a None per-line
    figure rather than being dropped, which would quietly turn "unmeasurable" into
    "not in the comparison" and invite the reader to rank them by cost alone.
    """
    pricing = pricing or PricingConfig()
    grouped: dict[str, list[SessionDetails]] = defaultdict(list)
    for detail in details:
        grouped[detail.session.source].append(detail)

    entries: list[ToolEfficiency] = []
    for source, source_details in grouped.items():
        tracked = source in FILE_EDIT_TRACKING_SOURCES
        lines_changed = 0
        files: set[str] = set()
        if tracked:
            for detail in source_details:
                for edit in detail.file_edits:
                    lines_changed += edit.insertions + edit.deletions
                    files.add(edit.path)
        cost = sum(estimate_detail_cost(detail, pricing) for detail in source_details)
        entries.append(
            ToolEfficiency(
                source=source,
                label=source_label(source),
                tracks_file_edits=tracked,
                sessions=len(source_details),
                estimated_cost_usd=cost,
                lines_changed=lines_changed,
                files_touched=len(files),
                cost_per_1k_lines=cost / (lines_changed / 1000) if lines_changed else None,
            )
        )
    entries.sort(key=lambda entry: (-entry.estimated_cost_usd, entry.label))
    return entries


def _has_verification_after_last_edit(detail: SessionDetails) -> bool:
    last_edit = -1
    last_verify = -1
    for index, call in enumerate(detail.tool_calls):
        if call.category == TOOL_CATEGORY_EDIT:
            last_edit = index
        elif call.is_verification and not call.is_error:
            last_verify = index
    return last_edit >= 0 and last_verify > last_edit


def _session_outcome(detail: SessionDetails) -> str | None:
    calls = detail.tool_calls
    if not calls:
        return None
    if any(call.is_pr_create and not call.is_error for call in calls):
        return "pr_created"
    if detail.abandoned_turns > 0:
        return "interrupted"
    if _has_verification_after_last_edit(detail):
        return "verified"
    tail = calls[-12:]
    if sum(1 for call in tail if call.is_error) >= 2:
        return "unresolved_errors"
    return "completed"


def summarize_outcomes_from_details(details: list[SessionDetails]) -> OutcomeSummary:
    """Classify how sessions ended from their ordered calls and turn signals.

    The vocabulary is deliberately conservative: ``blocked`` and ``incomplete``
    need error classes or final-reply text that the local sources do not expose,
    so sessions fall back to ``completed`` rather than being guessed into a
    stronger claim.
    """
    counts = {
        "pr_created": 0,
        "verified": 0,
        "completed": 0,
        "unresolved_errors": 0,
        "interrupted": 0,
    }
    edited_sessions = 0
    verified_after_edit = 0
    classified = 0
    supported = False
    for detail in details:
        if detail.tool_calls or detail.abandoned_turns:
            supported = True
        outcome = _session_outcome(detail)
        if outcome is not None:
            counts[outcome] += 1
            classified += 1
        if any(call.category == TOOL_CATEGORY_EDIT for call in detail.tool_calls):
            edited_sessions += 1
            if _has_verification_after_last_edit(detail):
                verified_after_edit += 1
    return OutcomeSummary(
        total_sessions=len(details),
        classified_sessions=classified,
        pr_created=counts["pr_created"],
        verified=counts["verified"],
        completed=counts["completed"],
        unresolved_errors=counts["unresolved_errors"],
        interrupted=counts["interrupted"],
        edited_sessions=edited_sessions,
        verified_after_edit=verified_after_edit,
        supported=supported,
    )


def _rereads_after_compaction(detail: SessionDetails) -> tuple[int, int]:
    positions = {event.after_call for event in detail.compaction_events}
    read_before: set[str] = set()
    compacted = False
    rereads = 0
    reads = 0
    for index, call in enumerate(detail.tool_calls):
        if index in positions:
            compacted = True
        path = call.file_path
        if not path:
            continue
        if call.is_file_edit:
            read_before.discard(path)
        elif call.is_file_read:
            reads += 1
            if compacted and path in read_before:
                rereads += 1
                read_before.discard(path)
            else:
                read_before.add(path)
    return rereads, reads


def summarize_context_hygiene_from_details(details: list[SessionDetails]) -> ContextHygieneSummary:
    sessions_with_compaction = 0
    compactions = 0
    peak_context_tokens: int | None = None
    pre_tokens_total = 0
    post_tokens_total = 0
    rereads_after_compaction = 0
    reads = 0
    supported = False
    for detail in details:
        if detail.compaction_events:
            sessions_with_compaction += 1
        if detail.compaction_events or detail.peak_context_tokens:
            supported = True
        compactions += len(detail.compaction_events)
        for event in detail.compaction_events:
            pre_tokens_total += event.pre_tokens or 0
            post_tokens_total += event.post_tokens or 0
        if detail.peak_context_tokens and (
            peak_context_tokens is None or detail.peak_context_tokens > peak_context_tokens
        ):
            peak_context_tokens = detail.peak_context_tokens
        rereads, session_reads = _rereads_after_compaction(detail)
        rereads_after_compaction += rereads
        reads += session_reads
    return ContextHygieneSummary(
        sessions=len(details),
        sessions_with_compaction=sessions_with_compaction,
        compactions=compactions,
        peak_context_tokens=peak_context_tokens,
        pre_tokens_total=pre_tokens_total,
        post_tokens_total=post_tokens_total,
        rereads_after_compaction=rereads_after_compaction,
        reads=reads,
        supported=supported,
    )


def _retry_failure_count(calls) -> int:
    count = 0
    for index, call in enumerate(calls):
        if not call.is_error:
            continue
        for later in calls[index + 1 : index + 4]:
            if later.fingerprint == call.fingerprint:
                count += 1
                break
    return count


def _duplicate_read_count(calls) -> int:
    read_paths: set[str] = set()
    count = 0
    for call in calls:
        path = call.file_path
        if not path:
            continue
        if call.is_file_edit:
            read_paths.discard(path)
        elif call.is_file_read:
            if path in read_paths:
                count += 1
            read_paths.add(path)
    return count


def summarize_waste_from_details(
    details: list[SessionDetails],
    pricing: PricingConfig | None = None,
) -> WasteSummary:
    """Estimate dollars spent on retries, abandonment, cold context, and re-reads.

    The sources record session totals, not per-request bills, so tool-level
    buckets allocate each session's cost evenly across its calls. The cache-miss
    figure is different: it is priced directly from fresh input tokens at the
    difference between the input and cached-read rate. Every figure is an
    estimate and the panel says so.
    """
    pricing = pricing or PricingConfig()
    total_cost = round(sum(estimate_detail_cost(detail, pricing) for detail in details), 4)
    retry_cost = 0.0
    abandoned_cost = 0.0
    cache_miss_cost = 0.0
    reread_cost = 0.0
    dead_subagent_cost = 0.0
    retry_calls = 0
    abandoned_sessions = 0
    cache_miss_tokens = 0
    reread_calls = 0
    dead_subagent_calls = 0
    for detail in details:
        calls = detail.tool_calls
        cost = estimate_detail_cost(detail, pricing)
        share = cost / len(calls) if calls else 0.0
        retries = _retry_failure_count(calls)
        retry_calls += retries
        retry_cost += retries * share
        outcome = _session_outcome(detail)
        if outcome == "unresolved_errors":
            abandoned_sessions += 1
            abandoned_cost += cost
        rereads = _duplicate_read_count(calls)
        reread_calls += rereads
        reread_cost += rereads * share
        failed_subagents = sum(
            1 for call in calls if call.subagent_type and call.is_error
        )
        dead_subagent_calls += failed_subagents
        dead_subagent_cost += failed_subagents * share
        if detail.request_count > 1:
            rates, _ = pricing.rates_for(detail.session.source, detail.session.model)
            fresh = detail.fresh_input_tokens()
            marginal_fresh = int(fresh * (detail.request_count - 1) / detail.request_count)
            premium = max(rates.input_usd_per_1k - rates.cached_read_usd_per_1k, 0.0)
            if marginal_fresh > 0 and premium > 0:
                cache_miss_tokens += marginal_fresh
                cache_miss_cost += marginal_fresh * premium / 1000.0
    entries = [
        WasteEntry(
            bucket="retry",
            label="Retries after failure",
            cost_usd=round(retry_cost, 4),
            amount=retry_calls,
            detail="Failed calls repeated with the same operation.",
        ),
        WasteEntry(
            bucket="abandoned",
            label="Abandoned sessions",
            cost_usd=round(abandoned_cost, 4),
            amount=abandoned_sessions,
            detail="Sessions that ended with unresolved tool errors.",
        ),
        WasteEntry(
            bucket="cache_miss",
            label="Cold-context premium",
            cost_usd=round(cache_miss_cost, 4),
            amount=cache_miss_tokens,
            detail="Fresh input that a warm cache would have read more cheaply.",
        ),
        WasteEntry(
            bucket="reread",
            label="Duplicate reads",
            cost_usd=round(reread_cost, 4),
            amount=reread_calls,
            detail="Files read again with no edit in between.",
        ),
        WasteEntry(
            bucket="dead_subagent",
            label="Failed subagents",
            cost_usd=round(dead_subagent_cost, 4),
            amount=dead_subagent_calls,
            detail="Subagent calls that returned an error.",
        ),
    ]
    raw_total = sum(entry.cost_usd for entry in entries)
    if raw_total > total_cost and raw_total > 0:
        scale = total_cost / raw_total
        entries = [
            WasteEntry(
                bucket=entry.bucket,
                label=entry.label,
                cost_usd=round(entry.cost_usd * scale, 4),
                amount=entry.amount,
                detail=entry.detail,
            )
            for entry in entries
        ]
        waste_cost = total_cost
    else:
        waste_cost = round(raw_total, 4)
    return WasteSummary(
        total_cost_usd=total_cost,
        waste_cost_usd=waste_cost,
        entries=entries,
        estimated=True,
    )


def _capability_entries(details: list[SessionDetails], attribute: str, *, limit: int = 10) -> list[CapabilityEntry]:
    calls: Counter[str] = Counter()
    errors: Counter[str] = Counter()
    sessions: dict[str, set[str]] = defaultdict(set)
    for detail in details:
        for call in detail.tool_calls:
            name = getattr(call, attribute, None)
            if not name:
                continue
            calls[name] += 1
            sessions[name].add(detail.session.session_id)
            if call.is_error:
                errors[name] += 1
    return [
        CapabilityEntry(
            name=name,
            calls=count,
            errors=errors[name],
            sessions=len(sessions[name]),
        )
        for name, count in calls.most_common(max(limit, 0))
    ]


def summarize_behavior_from_details(
    details: list[SessionDetails],
    *,
    tool_limit: int = 12,
) -> BehaviorSummary | None:
    """Aggregate what the agents actually did, independently of what they cost.

    Repeated calls are counted per session, because the same command run twice in one
    session is redundant work, while the same command run once a week for a month is a
    routine. ``supported`` is false when nothing in scope reported tool calls, so an
    empty panel can distinguish "no tool use" from "this source does not record tool use".
    """
    all_calls = [call for detail in details for call in detail.tool_calls]
    if not all_calls:
        return BehaviorSummary(
            total_calls=0,
            error_calls=0,
            repeated_calls=0,
            sessions_with_calls=0,
            abandoned_turns=sum(detail.abandoned_turns for detail in details),
            read_calls=0,
            edit_calls=0,
            categories=[],
            tools=[],
            supported=False,
        )

    per_session: dict[str, Counter[str]] = defaultdict(Counter)
    repeated = 0
    repeated_duration_ms = 0
    total_duration_ms = 0
    timed_calls = 0
    for detail in details:
        seen = per_session[detail.session.session_id]
        for call in detail.tool_calls:
            seen[call.fingerprint] += 1
            if seen[call.fingerprint] > 1:
                repeated += 1
                if call.duration_ms is not None:
                    repeated_duration_ms += call.duration_ms
            if call.duration_ms is not None:
                total_duration_ms += call.duration_ms
                timed_calls += 1

    recovered_errors = 0
    recovered_tool_errors: Counter[str] = Counter()
    for detail in details:
        pending: dict[str, int] = {}
        for call in detail.tool_calls:
            if call.is_error:
                pending[call.fingerprint] = pending.get(call.fingerprint, 0) + 1
            elif call.fingerprint in pending:
                recovered = pending.pop(call.fingerprint)
                recovered_errors += recovered
                recovered_tool_errors[call.name] += recovered

    category_calls: Counter[str] = Counter()
    category_errors: Counter[str] = Counter()
    tool_names: Counter[str] = Counter()
    tool_errors: Counter[str] = Counter()
    tool_durations: Counter[str] = Counter()
    tool_categories: dict[str, str] = {}

    for call in all_calls:
        category_calls[call.category] += 1
        tool_names[call.name] += 1
        tool_categories.setdefault(call.name, call.category)
        if call.is_error:
            category_errors[call.category] += 1
            tool_errors[call.name] += 1
        if call.duration_ms is not None:
            tool_durations[call.name] += call.duration_ms

    categories = [
        ToolCategoryEntry(
            category=key,
            label=TOOL_CATEGORY_LABELS.get(key, key.title()),
            calls=category_calls[key],
            errors=category_errors[key],
        )
        for key in TOOL_CATEGORY_ORDER
        if category_calls[key]
    ]
    ranked_names = tool_names.most_common(max(tool_limit, 0))
    tools = [
        ToolUsageEntry(
            name=name,
            category=tool_categories.get(name, TOOL_CATEGORY_OTHER),
            calls=count,
            errors=tool_errors[name],
            total_duration_ms=tool_durations[name],
            recovered_errors=recovered_tool_errors[name],
        )
        for name, count in ranked_names
    ]
    return BehaviorSummary(
        total_calls=len(all_calls),
        error_calls=sum(1 for call in all_calls if call.is_error),
        repeated_calls=repeated,
        sessions_with_calls=sum(1 for counter in per_session.values() if counter),
        abandoned_turns=sum(detail.abandoned_turns for detail in details),
        read_calls=category_calls[TOOL_CATEGORY_READ],
        edit_calls=category_calls[TOOL_CATEGORY_EDIT],
        categories=categories,
        tools=tools,
        supported=True,
        repeated_duration_ms=repeated_duration_ms,
        total_duration_ms=total_duration_ms,
        timed_calls=timed_calls,
        recovered_errors=recovered_errors,
        mcp_servers=_capability_entries(details, "mcp_server"),
        skills=_capability_entries(details, "skill"),
        subagent_types=_capability_entries(details, "subagent_type"),
    )


def summarize_behavior_takeaways(behavior: BehaviorSummary | None) -> list[str]:
    if behavior is None or not behavior.supported or not behavior.total_calls:
        return []
    lines: list[str] = []
    if behavior.error_rate is not None and behavior.error_rate >= 0.05:
        lines.append(
            f"{behavior.error_rate * 100:.0f}% of tool calls failed "
            f"({behavior.error_calls:,} of {behavior.total_calls:,})."
        )
    if behavior.repeat_rate is not None and behavior.repeat_rate >= 0.1:
        lines.append(
            f"{behavior.repeated_calls:,} calls repeated work already done in the same "
            f"session ({behavior.repeat_rate * 100:.0f}% of all calls)."
        )
    if behavior.repeat_time_rate is not None and behavior.repeat_time_rate >= 0.2:
        lines.append(
            f"Repeated calls consumed {behavior.repeat_time_rate * 100:.0f}% of tool time "
            f"({_fmt_tool_time(behavior.repeated_duration_ms)} of "
            f"{_fmt_tool_time(behavior.total_duration_ms)})."
        )
    if behavior.error_calls >= 3 and behavior.error_recovery_rate is not None:
        recovered = behavior.error_recovery_rate
        if recovered < 0.5:
            unrecovered_noun = "call" if behavior.unrecovered_errors == 1 else "calls"
            lines.append(
                f"Only {recovered * 100:.0f}% of the {behavior.error_calls:,} tool failures were "
                f"retried to success in-session; {behavior.unrecovered_errors:,} failed {unrecovered_noun} "
                "were never resolved."
            )
        elif recovered >= 0.7:
            lines.append(
                f"Resolved {behavior.recovered_errors:,} of {behavior.error_calls:,} tool failures "
                "in-session by retrying."
            )
    if behavior.read_write_ratio is not None and behavior.read_write_ratio >= 8:
        lines.append(
            f"Read-heavy work: {behavior.read_calls:,} reads against "
            f"{behavior.edit_calls:,} edits."
        )
    if behavior.abandoned_turns:
        lines.append(
            f"{behavior.abandoned_turns} turn{'s were' if behavior.abandoned_turns != 1 else ' was'} "
            "abandoned before finishing."
        )
    return lines


def _fmt_tool_time(ms: int) -> str:
    if ms < 60_000:
        return f"{ms / 1000:.0f}s"
    minutes = ms / 60_000
    if minutes < 60:
        return f"{minutes:.0f}m"
    return f"{minutes / 60:.1f}h"


def _fmt_ratio_pct(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value * 100:.0f}%"


def _fmt_hour(hour: int) -> str:
    if hour == 0:
        return "12 AM"
    if hour < 12:
        return f"{hour} AM"
    if hour == 12:
        return "12 PM"
    return f"{hour - 12} PM"


def _build_breakdown(grouped: dict[str, list[SessionDetails]], pricing: PricingConfig) -> list[BreakdownEntry]:
    entries: list[BreakdownEntry] = []
    for name, details in grouped.items():
        total_tokens = sum(detail.effective_total_tokens() for detail in details)
        entries.append(
            BreakdownEntry(
                name=name,
                sessions=len(details),
                requests=sum(detail.request_count for detail in details),
                total_tokens=total_tokens,
                estimated_cost_usd=round(sum(estimate_detail_cost(detail, pricing) for detail in details), 4),
            )
        )
    return sorted(entries, key=lambda entry: (-entry.total_tokens, entry.name))


def _project_concentration_from_totals(project_totals: dict[str, int]) -> tuple[float | None, float | None]:
    """Top-1 and top-3 project share in one pass over a single aggregation.

    Previously the same aggregation was rebuilt twice per window, once for top-1
    and once for top-3; with a window per source the pair ran 40 times a run.
    """
    if not project_totals:
        return None, None
    total_tokens = sum(project_totals.values())
    if total_tokens <= 0:
        return None, None
    ranked = sorted(project_totals.values(), reverse=True)
    return sum(ranked[:1]) / total_tokens, sum(ranked[:3]) / total_tokens


def _streak_days(active_days: set[date]) -> int:
    """Longest run of consecutive active days, given a day set in one timezone.

    The day set is bucketed with the same timezone as everything else on the page
    (``now.tzinfo``), so the streak matches the day histogram instead of using the
    system timezone that nothing else on the page references.
    """
    if not active_days:
        return 0
    ordered = sorted(active_days)
    longest = 1
    current = 1
    for previous, current_day in zip(ordered, ordered[1:]):
        if (current_day - previous).days == 1:
            current += 1
            longest = max(longest, current)
        else:
            current = 1
    return longest


def _model_switching_rate(details: list[SessionDetails]) -> float | None:
    ordered_models = [detail.session.model or "unknown" for detail in sorted(details, key=lambda detail: detail.session.created_at)]
    if len(ordered_models) < 2:
        return None
    switches = sum(1 for previous, current in zip(ordered_models, ordered_models[1:]) if previous != current)
    transitions = len(ordered_models) - 1
    return switches / transitions if transitions else None


def summarize_leaks(
    *,
    behavior: BehaviorSummary | None = None,
    branches: BranchSummary | None = None,
    efficiency: EfficiencySummary | None = None,
    max_items: int = 5,
) -> LeakSummary:
    entries: list[LeakEntry] = []
    if behavior and behavior.supported and behavior.total_calls > 0:
        if behavior.repeat_time_rate is not None and behavior.repeat_time_rate >= 0.1:
            entries.append(
                LeakEntry(
                    category="repeats",
                    description=f"Repeated work took {behavior.repeat_time_rate * 100:.1f}% of tool time ({behavior.repeated_calls} repeats)",
                    tool=None,
                    cost_usd=None,
                    impact=behavior.repeat_time_rate,
                )
            )
        elif behavior.repeat_rate is not None and behavior.repeat_rate >= 0.1:
            entries.append(
                LeakEntry(
                    category="repeats",
                    description=f"{behavior.repeat_rate * 100:.1f}% of calls repeated ({behavior.repeated_calls})",
                    tool=None,
                    cost_usd=None,
                    impact=behavior.repeat_rate,
                )
            )
        if behavior.error_rate is not None and behavior.error_rate >= 0.05 and behavior.error_calls > 5:
            entries.append(
                LeakEntry(
                    category="error_tool",
                    description=f"{behavior.error_calls} tool failures ({behavior.error_rate * 100:.1f}% error rate)",
                    tool=None,
                    impact=behavior.error_rate,
                )
            )
    if branches and branches.supported and branches.idle_branches:
        top_idle = sorted(branches.idle_branches, key=lambda b: b.estimated_cost_usd, reverse=True)[0]
        if top_idle.estimated_cost_usd > 0.01:
            entries.append(
                LeakEntry(
                    category="idle_branch",
                    description=f"Quiet branch {top_idle.project_name}/{top_idle.name} idle {top_idle.idle_days}d (${top_idle.estimated_cost_usd:.2f})",
                    project=top_idle.project_name,
                    branch=top_idle.name,
                    cost_usd=top_idle.estimated_cost_usd,
                    impact=float(top_idle.idle_days),
                )
            )
    if efficiency and efficiency.tracked and efficiency.hotspots:
        top = efficiency.hotspots[0]
        if top.sessions >= 3 or top.deletions > 0:
            entries.append(
                LeakEntry(
                    category="rewritten_file",
                    description=f"{top.path} rewritten in {top.sessions} sessions (net {top.net_lines:+d})",
                    cost_usd=None,
                    impact=float(top.sessions),
                )
            )
    seen = set()
    out = []
    for e in entries:
        k = (e.category, e.description)
        if k not in seen:
            seen.add(k)
            out.append(e)
    return LeakSummary(entries=out[:max_items], has_leaks=bool(out))


def summarize_runway(
    daily_points: list[DailyPoint],
    costs: CostSummary | None = None,
    budget: BudgetConfig | None = None,
    days_window: int = 7,
    now: datetime | None = None,
) -> RunwayInfo:
    budget = budget or BudgetConfig()
    if budget.monthly_limit_usd is None:
        return RunwayInfo(status="unknown", message="")
    current_time = now or datetime.now().astimezone()
    current_day = current_time.date()
    spend_recent = 0.0
    start_day = current_day - timedelta(days=max(days_window, 1) - 1)
    for point in daily_points:
        try:
            pdate = datetime.strptime(point.day, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            continue
        if start_day <= pdate <= current_day:
            spend_recent += point.estimated_cost_usd
    burn = spend_recent / days_window if days_window > 0 else 0.0
    month_spent = (
        costs.calendar_month_cost_usd
        if costs and costs.calendar_month_cost_usd is not None
        else (costs.month_cost_usd if costs else 0.0)
    )
    next_month = current_day.replace(day=28) + timedelta(days=4)
    first_next = next_month.replace(day=1)
    last_day = first_next - timedelta(days=1)
    days_left = max((last_day - current_day).days, 0)
    status = "unknown"
    message = ""
    days_until_exceed = None
    if budget.monthly_limit_usd <= 0:
        return RunwayInfo(status="unknown", message="")
    remaining = budget.monthly_limit_usd - month_spent
    if burn > 0 and remaining > 0:
        days_until_exceed = int(max(remaining / burn, 0))
    elif burn <= 0 and remaining > 0:
        days_until_exceed = days_left
    ratio = month_spent / budget.monthly_limit_usd if budget.monthly_limit_usd > 0 else 0
    warn_ratio = budget.warn_at_ratio if budget.warn_at_ratio > 0 else 0.8
    if month_spent >= budget.monthly_limit_usd:
        status = "exceeding"
        message = f"Over budget: ${month_spent:.2f} this month (limit ${budget.monthly_limit_usd:.2f})"
    elif month_spent + burn * days_left > budget.monthly_limit_usd:
        status = "approaching"
        message = f"Projected to exceed your monthly limit by ${burn * days_left - remaining:.2f} at this pace."
    elif ratio >= warn_ratio:
        status = "approaching"
        msg = f"Approaching budget: {ratio * 100:.0f}% of limit"
        if days_until_exceed is not None:
            msg += f" (~{days_until_exceed} days)"
        message = msg
    else:
        status = "on_track"
        msg = f"On track: {ratio * 100:.0f}% of limit"
        if days_until_exceed is not None:
            msg += f" (~{days_until_exceed} days at current burn)"
        message = msg
    return RunwayInfo(
        days_until_exceed=days_until_exceed,
        burn_rate_usd_per_day=round(burn, 4),
        spend_last_days_usd=round(spend_recent, 4),
        days_in_window=days_window,
        monthly_limit_usd=budget.monthly_limit_usd,
        status=status,
        message=message,
    )


def summarize_efficiency_trend(
    details: list[SessionDetails],
    window_labels: list[str] | None = None,
    pricing: PricingConfig | None = None,
    *,
    now: datetime | None = None,
    max_points: int = 12,
) -> EfficiencyTrend:
    """Bucket a window's sessions by week or month and compare efficiency.

    The old stub returned one point whose metrics were all ``None`` whenever a
    label was supplied, so the panel looked populated but said nothing. Buckets
    are chosen from the span of the data: weekly for a window under roughly two
    months, monthly for longer histories. Empty buckets are omitted rather than
    drawn as zero, which would read as a collapse in efficiency.
    """
    pricing = pricing or PricingConfig()
    if not details:
        return EfficiencyTrend(points=[], supported=False)
    current_time = now or datetime.now().astimezone()
    tracking_timezone = current_time.tzinfo
    days = [local_date(detail.session.created_at, tracking_timezone) for detail in details]
    span_days = (max(days) - min(days)).days if days else 0
    by_week = span_days <= 60

    buckets: dict[date, list[SessionDetails]] = defaultdict(list)
    for detail in details:
        day = local_date(detail.session.created_at, tracking_timezone)
        if by_week:
            key = day - timedelta(days=day.weekday())
        else:
            key = day.replace(day=1)
        buckets[key].append(detail)

    points: list[EfficiencyTrendPoint] = []
    for key in sorted(buckets)[-max(max_points, 1):]:
        bucket = buckets[key]
        efficiency = summarize_efficiency_from_details(bucket, pricing=pricing)
        behavior = summarize_behavior_from_details(bucket)
        summary = summarize_details("", bucket, pricing, timezone=tracking_timezone)
        points.append(
            EfficiencyTrendPoint(
                label=key.isoformat(),
                cost_per_1k_lines=efficiency.cost_per_1k_lines,
                read_write_ratio=behavior.read_write_ratio if behavior else None,
                read_only_cost_share=efficiency.read_only_cost_share,
                cache_ratio=summary.cache_ratio,
            )
        )
    return EfficiencyTrend(points=points, supported=any(point.cost_per_1k_lines is not None for point in points))

def summarize_regression(
    current: dict[str, Any] | None = None,
    previous: dict[str, Any] | None = None,
) -> tuple[RegressionDiff, list[str]]:
    diff = RegressionDiff(has_change=False, lines=[])
    lines_out: list[str] = []
    if not current or not previous:
        return diff, lines_out
    def getf(d, k):
        try:
            return float(d.get(k)) if d.get(k) is not None else None
        except Exception:
            return None
    def geti(d, k):
        try:
            return int(d.get(k)) if d.get(k) is not None else 0
        except Exception:
            return 0
    changes = []
    c_cpk = getf(current, 'cost_per_1k_lines')
    p_cpk = getf(previous, 'cost_per_1k_lines')
    if c_cpk is not None and p_cpk is not None and p_cpk > 0:
        pd = (c_cpk - p_cpk) / p_cpk * 100.0
        if abs(pd) >= 1.0:
            changes.append(f"cost/1k {pd:+.1f}% (${p_cpk:.2f}→${c_cpk:.2f})")
    c_rr = getf(current, 'repeat_rate')
    p_rr = getf(previous, 'repeat_rate')
    if c_rr is not None and p_rr is not None:
        pd = (c_rr - p_rr) * 100.0
        if abs(pd) >= 2.0:
            changes.append(f"repeats {pd:+.0f}pp ({p_rr*100:.0f}%→{c_rr*100:.0f}%)")
    c_ros = getf(current, 'read_only_cost_share')
    p_ros = getf(previous, 'read_only_cost_share')
    if c_ros is not None and p_ros is not None:
        pd = (c_ros - p_ros) * 100.0
        if abs(pd) >= 2.0:
            changes.append(f"read-only share {pd:+.0f}pp")
    if changes:
        diff = RegressionDiff(has_change=True, lines=changes)
        lines_out = [f"vs last run: {', '.join(changes)}"]
    return diff, lines_out
