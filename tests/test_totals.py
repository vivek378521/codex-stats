from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codex_stats.models import SessionDetails, SessionRecord
from codex_stats.sources import Source
from codex_stats.totals import compute_total_stats


def _detail(source: str, tokens: int, requests: int) -> SessionDetails:
    now = datetime.now(timezone.utc)
    record = SessionRecord(
        session_id=f"{source}-{tokens}",
        created_at=now,
        updated_at=now,
        cwd="/tmp/project",
        model=None,
        model_provider=source,
        tokens_used=tokens,
        rollout_path=Path("/tmp/session.jsonl"),
        git_branch=None,
        git_origin_url=None,
        source=source,
    )
    return SessionDetails(
        session=record,
        request_count=requests,
        input_tokens=None,
        output_tokens=None,
        cached_input_tokens=None,
        reasoning_output_tokens=None,
        total_tokens_from_rollout=tokens,
        started_at=now,
    )


class TotalsTestCase(unittest.TestCase):
    def test_compute_total_stats_sums_sources_and_uses_cache(self) -> None:
        codex = [_detail("codex", 100, 2), _detail("codex", 50, 1)]
        claude = [_detail("claude", 25, 1)]
        sources = [
            Source("codex", "Codex", "", True, "/tmp/codex", lambda: codex),
            Source("claude", "Claude Code", "", True, "/tmp/claude", lambda: (_ for _ in ()).throw(RuntimeError("broken"))),
            Source("hermes", "Hermes", "", True, "/tmp/hermes", lambda: claude),
        ]
        cache = mock.Mock()
        cache.get.side_effect = [None, None, claude]
        paths = mock.Mock(dashboard_file=Path("/tmp/cache/dashboard.html"))
        with mock.patch("codex_stats.totals.iter_sources", return_value=sources), mock.patch(
            "codex_stats.totals.IngestCache", return_value=cache
        ):
            stats = compute_total_stats(paths)
        self.assertEqual(stats.total_tokens, 175)
        self.assertEqual(stats.requests, 4)
        self.assertEqual(stats.sessions, 3)
        self.assertEqual(stats.clis, {"codex": 150, "hermes": 25})
        self.assertEqual(stats.cost_micros, 0)
        cache.put.assert_called_once()
        cache.save.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
