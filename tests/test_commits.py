from __future__ import annotations

import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codex_stats.commits import GitCommit, summarize_commit_costs
from codex_stats.config import PricingConfig
from codex_stats.models import (
    CACHED_WITHIN_INPUT,
    FileEdit,
    SessionDetails,
    SessionRecord,
    ToolCall,
)

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _detail(
    session_id: str,
    *,
    updated_at: datetime,
    cost: float,
    files: tuple[FileEdit, ...] = (),
    calls: tuple[ToolCall, ...] = (),
) -> SessionDetails:
    record = SessionRecord(
        session_id=session_id,
        created_at=updated_at - timedelta(minutes=30),
        updated_at=updated_at,
        cwd="/tmp/repo",
        model="gpt-5.4",
        model_provider="openai",
        tokens_used=1000,
        rollout_path=Path("/tmp/rollout.jsonl"),
        git_branch="main",
        git_origin_url=None,
        source="codex",
    )
    return SessionDetails(
        session=record,
        request_count=1,
        input_tokens=100,
        output_tokens=50,
        cached_input_tokens=0,
        reasoning_output_tokens=0,
        total_tokens_from_rollout=1000,
        started_at=record.created_at,
        recorded_cost_usd=cost,
        file_edits=files,
        tool_calls=calls,
        token_accounting=CACHED_WITHIN_INPUT,
    )


class CommitCostTest(unittest.TestCase):
    def test_attributes_each_session_to_the_nearest_commit(self) -> None:
        commits = [
            GitCommit("a" * 40, "aaaaaaa", T0 + timedelta(hours=2), "Second"),
            GitCommit("b" * 40, "bbbbbbb", T0, "First"),
        ]
        details = [
            _detail("s1", updated_at=T0 + timedelta(minutes=10), cost=1.25),
            _detail("s2", updated_at=T0 + timedelta(hours=1, minutes=50), cost=2.50),
        ]
        recent = summarize_commit_costs(commits, details, pricing=PricingConfig())
        self.assertEqual([commit.short_hash for commit in recent], ["aaaaaaa", "bbbbbbb"])
        self.assertEqual([commit.estimated_cost_usd for commit in recent], [2.50, 1.25])
        self.assertEqual([commit.sessions for commit in recent], [1, 1])
        self.assertEqual(recent[0].session_details[0].session_id, "s2")
        self.assertEqual(recent[0].session_details[0].estimated_cost_usd, 2.50)

    def test_commit_sessions_include_a_work_summary(self) -> None:
        commits = [GitCommit("a" * 40, "aaaaaaa", T0, "Only")]
        details = [
            _detail(
                "s1",
                updated_at=T0,
                cost=1.0,
                files=(
                    FileEdit("/tmp/repo/src/cli.py", "update", 4, 1),
                    FileEdit("/tmp/repo/src/cli.py", "update", 2, 0),
                    FileEdit("/tmp/repo/src/display.py", "update", 1, 1),
                ),
                calls=(
                    ToolCall("apply_patch", "edit", "edit:1", "completed"),
                    ToolCall("bash", "exec", "exec:1", "completed"),
                ),
            )
        ]
        recent = summarize_commit_costs(commits, details, pricing=PricingConfig())
        session = recent[0].session_details[0]
        self.assertEqual(session.edit_count, 3)
        self.assertEqual(session.file_count, 2)
        self.assertEqual(session.top_files, ("cli.py", "display.py"))
        self.assertEqual(session.top_tools, ("apply_patch", "bash"))

    def test_limit_keeps_the_newest_commits(self) -> None:
        commits = [
            GitCommit("a" * 40, "aaaaaaa", T0 + timedelta(days=1), "New"),
            GitCommit("b" * 40, "bbbbbbb", T0, "Old"),
        ]
        details = [_detail("s1", updated_at=T0, cost=1.0)]
        recent = summarize_commit_costs(commits, details, pricing=PricingConfig(), limit=1)
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent[0].subject, "New")

    def test_empty_inputs_return_no_commits(self) -> None:
        self.assertEqual(
            summarize_commit_costs([], [_detail("s1", updated_at=T0, cost=1.0)], pricing=PricingConfig()),
            [],
        )
        self.assertEqual(
            summarize_commit_costs(
                [GitCommit("a" * 40, "aaaaaaa", T0, "Only")],
                [],
                pricing=PricingConfig(),
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
