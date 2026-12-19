"""Local, daily comparison facts. Keep identifiers and raw tool arguments out of the report."""

from collections import Counter
from datetime import datetime
from typing import Any

from .config import RATE_SNAPSHOT_DATE, BudgetConfig, PricingConfig
from .metrics import estimate_detail_cost, local_date, uses_recorded_cost
from .models import SessionDetails
from .sources import source_label


def comparison_data(
    details: list[SessionDetails], now: datetime, pricing: PricingConfig, budget: BudgetConfig
) -> dict[str, Any]:
    projects: dict[str, str] = {}
    groups: dict[tuple[str, str, str, str], Counter[str]] = {}
    costs: Counter[tuple[str, str, str, str]] = Counter()
    edits: Counter[tuple[str, str, str, str, str]] = Counter()
    for detail in details:
        session = detail.session
        day = local_date(session.created_at, now.tzinfo).isoformat()
        key = session.project_key
        projects[key] = session.project_name or "Unknown workspace"
        group = (day, key, source_label(session.source), session.model or "Unreported")
        row = groups.setdefault(group, Counter())
        row["sessions"] += 1
        row["tokens"] += detail.effective_total_tokens()
        row["editing"] += int(bool(detail.file_edits))
        row["calls"] += len(detail.tool_calls)
        row["errors"] += sum(call.is_error for call in detail.tool_calls)
        if detail.cached_input_tokens is not None and detail.input_tokens is not None:
            split = detail.token_split()
            row["input"] += split.input_total
            row["cached"] += split.cached_read
        for edit in detail.file_edits:
            edits[(*group, edit.path)] += 1
        if uses_recorded_cost(detail) or (
            not pricing.rates_for(session.source, session.model)[1]
            and (detail.token_split().total or not detail.effective_total_tokens())
        ):
            # Store microdollars to keep the counters integral.
            cost = round(estimate_detail_cost(detail, pricing) * 1_000_000)
            costs[group] += cost
            if detail.file_edits:
                row["editCost"] += cost
        else:
            row["missing"] += 1
    names = Counter(projects.values())
    labels = [name if names[name] == 1 else f"{name} · {i + 1}" for i, name in enumerate(projects.values())]
    indexes = {key: i for i, key in enumerate(projects)}
    for (day, key, source, model, _), count in edits.items():
        row = groups[day, key, source, model]
        row["maxEdits"] = max(row["maxEdits"], count)
    return dict(
        today=now.date().isoformat(),
        rates=RATE_SNAPSHOT_DATE,
        limit=budget.monthly_limit_usd,
        projects=labels,
        rows=[
            dict(day=d, project=indexes[p], source=s, model=m, cost=costs[d, p, s, m], **row)
            for (d, p, s, m), row in sorted(groups.items())
        ],
    )
