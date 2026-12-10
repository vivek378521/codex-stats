from __future__ import annotations

import os

from .config import Paths
from .ingest import ENV_MAX_SESSIONS
from .leaderboard import LocalStats
from .sources import iter_sources
from .state import IngestCache, ingest_fingerprint


def compute_total_stats(paths: Paths | None = None) -> LocalStats:
    resolved = paths or Paths.discover()
    cache = IngestCache(resolved.dashboard_file.parent)
    max_sessions = os.environ.get(ENV_MAX_SESSIONS, "")
    by_source: dict[str, int] = {}
    total = 0
    requests = 0
    sessions = 0

    for source in iter_sources(resolved):
        fingerprint = ingest_fingerprint(source.path_hint, max_sessions)
        details = cache.get(source.key, fingerprint)
        if details is None:
            try:
                details = source.ingest()
            except Exception:
                details = []
            else:
                cache.put(source.key, fingerprint, details)
        source_total = sum(detail.effective_total_tokens() for detail in details)
        by_source[source.key] = source_total
        total += source_total
        requests += sum(detail.request_count for detail in details)
        sessions += len(details)

    cache.save()
    return LocalStats(
        total_tokens=total,
        requests=requests,
        sessions=sessions,
        cost_micros=0,
        clis={key: value for key, value in by_source.items() if value > 0},
    )
