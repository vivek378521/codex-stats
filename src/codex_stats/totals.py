from __future__ import annotations

import os

from .config import Paths, load_pricing_or_default
from .ingest import ENV_MAX_SESSIONS
from .leaderboard import LocalStats
from .metrics import summarize_details
from .models import SessionDetails
from .sources import iter_sources
from .state import IngestCache, ingest_fingerprint
from .t3 import merge_t3


def compute_total_stats(paths: Paths | None = None) -> LocalStats:
    resolved = paths or Paths.discover()
    cache = IngestCache(resolved.dashboard_file.parent)
    max_sessions = os.environ.get(ENV_MAX_SESSIONS, "")
    by_source: dict[str, int] = {}
    all_details: list[SessionDetails] = []
    pricing, warning = load_pricing_or_default(resolved)
    if warning:
        print(f"Using built-in pricing: {warning}")

    sources = list(iter_sources(resolved))
    rows: dict[str, list[SessionDetails]] = {}
    for source in sources:
        fingerprint = ingest_fingerprint(source.path_hint, max_sessions)
        details = cache.get(source.key, fingerprint)
        if details is None:
            try:
                details = source.ingest()
            except Exception:
                details = []
            else:
                cache.put(source.key, fingerprint, details)
        rows[source.key] = details
    merge_t3(sources, rows, [])
    for key, details in rows.items():
        by_source[key] = sum(detail.effective_total_tokens() for detail in details)
        all_details.extend(details)

    cache.save()
    summary = summarize_details("all time", all_details, pricing)
    return LocalStats(
        total_tokens=summary.total_tokens,
        requests=summary.requests,
        sessions=summary.sessions,
        cost_micros=round(summary.estimated_cost_usd * 1_000_000),
        clis={key: value for key, value in by_source.items() if value > 0},
    )
