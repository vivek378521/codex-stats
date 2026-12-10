from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codex_stats.config import PricingConfig
from codex_stats.models import (
    CACHED_WITHIN_INPUT,
    CompactionEvent,
    FileEdit,
    SessionDetails,
    SessionRecord,
    ToolCall,
)
from codex_stats.policy import (
    POLICY_END_MARKER,
    POLICY_START_MARKER,
    apply_policy,
    collect_policy_findings,
    format_policy_report,
    merge_policy_block,
    policy_output_path,
    policy_overwrite_targets,
    render_policy_block,
)


def _detail(
    session_id: str,
    *,
    calls: tuple[ToolCall, ...] = (),
    edits: tuple[FileEdit, ...] = (),
    compactions: tuple[CompactionEvent, ...] = (),
    cwd: str = "/tmp/repo",
    cost: float = 1.0,
    source: str = "codex",
) -> SessionDetails:
    now = datetime(2026, 4, 3, 12, 0, tzinfo=UTC)
    record = SessionRecord(
        session_id=session_id,
        created_at=now,
        updated_at=now + timedelta(minutes=10),
        cwd=cwd,
        model="gpt-5.4",
        model_provider="openai",
        tokens_used=1000,
        rollout_path=Path("/tmp/rollout.jsonl"),
        git_branch="main",
        git_origin_url=None,
        source=source,
    )
    return SessionDetails(
        session=record,
        request_count=2,
        input_tokens=100,
        output_tokens=50,
        cached_input_tokens=10,
        reasoning_output_tokens=0,
        total_tokens_from_rollout=1000,
        started_at=now,
        recorded_cost_usd=cost,
        file_edits=edits,
        tool_calls=calls,
        compaction_events=compactions,
        token_accounting=CACHED_WITHIN_INPUT,
    )


def _read(path: str, fingerprint: str | None = None) -> ToolCall:
    return ToolCall("read_file", "read", fingerprint or f"read:{path}", "completed", file_path=path)


def _edit(path: str) -> ToolCall:
    return ToolCall("apply_patch", "edit", f"edit:{path}", "completed", file_path=path)


def _error(name: str, fingerprint: str) -> ToolCall:
    return ToolCall(name, "exec", fingerprint, "error")


class PolicyGeneratorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.project = Path("/tmp/repo")

    def _keys(self, details: list[SessionDetails]) -> set[str]:
        report = collect_policy_findings(details, project_path=self.project, pricing=PricingConfig())
        return {finding.key for finding in report.findings}

    def test_retry_rule_names_the_repeated_file(self) -> None:
        path = "/tmp/repo/src/display.py"
        calls = (
            ToolCall("edit", "edit", "edit:display", "error", file_path=path),
            ToolCall("edit", "edit", "edit:display", "error", file_path=path),
            ToolCall("edit", "edit", "edit:display", "error", file_path=path),
            ToolCall("edit", "edit", "edit:display", "completed", file_path=path),
        )
        report = collect_policy_findings(
            [_detail("s1", calls=calls)],
            project_path=self.project,
            pricing=PricingConfig(),
        )
        finding = next(item for item in report.findings if item.key == "retry_loop")
        self.assertIn("`src/display.py`", finding.rule)
        self.assertIn("Most repeated", finding.evidence)

    def test_retry_loop_becomes_a_rule(self) -> None:
        calls = (
            _error("bash", "exec:pytest"),
            _error("bash", "exec:pytest"),
            _error("bash", "exec:pytest"),
            ToolCall("bash", "exec", "exec:pytest", "completed"),
        )
        keys = self._keys([_detail("s1", calls=calls)])
        self.assertIn("retry_loop", keys)

    def test_verification_rule_names_commands_used_in_the_repo(self) -> None:
        edit_a = FileEdit("/tmp/repo/src/a.py", "update", 3, 1)
        edit_b = FileEdit("/tmp/repo/src/b.py", "update", 1, 0)
        details = [
            _detail("s1", calls=(_edit("/tmp/repo/src/a.py"),), edits=(edit_a,)),
            _detail("s2", calls=(_edit("/tmp/repo/src/b.py"),), edits=(edit_b,)),
            _detail(
                "s3",
                calls=(
                    ToolCall("bash", "exec", "exec:ruff", "completed", verb="ruff", is_verification=True),
                    ToolCall("bash", "exec", "exec:mypy", "completed", verb="mypy", is_verification=True),
                    ToolCall("bash", "exec", "exec:ruff", "completed", verb="ruff", is_verification=True),
                ),
            ),
        ]
        report = collect_policy_findings(details, project_path=self.project, pricing=PricingConfig())
        finding = next(item for item in report.findings if item.key == "verify_edits")
        self.assertIn("`ruff`", finding.rule)
        self.assertIn("`mypy`", finding.rule)
        self.assertIn("Most common successful verification commands", finding.evidence)

    def test_verification_gap_becomes_a_rule(self) -> None:
        edit = FileEdit("/tmp/repo/src/a.py", "update", 3, 1)
        details = [
            _detail("s1", calls=(_edit("/tmp/repo/src/a.py"),), edits=(edit,)),
            _detail("s2", calls=(_edit("/tmp/repo/src/b.py"),), edits=(FileEdit("/tmp/repo/src/b.py", "update", 1, 0),)),
        ]
        keys = self._keys(details)
        self.assertIn("verify_edits", keys)

    def test_rereads_after_compaction_becomes_a_rule(self) -> None:
        calls = (_read("/tmp/repo/a.py"), _read("/tmp/repo/a.py"))
        details = [
            _detail("s1", calls=calls, compactions=(CompactionEvent(after_call=1),)),
            _detail("s2", calls=calls, compactions=(CompactionEvent(after_call=1),)),
            _detail("s3", calls=calls, compactions=(CompactionEvent(after_call=1),)),
        ]
        report = collect_policy_findings(details, project_path=self.project, pricing=PricingConfig())
        keys = {finding.key for finding in report.findings}
        self.assertIn("reread_after_compaction", keys)
        self.assertNotIn("duplicate_reads", keys)
        finding = next(item for item in report.findings if item.key == "reread_after_compaction")
        self.assertIn("`a.py`", finding.rule)
        self.assertIn("Most re-read", finding.evidence)

    def test_duplicate_reads_become_a_rule_without_compaction(self) -> None:
        calls = (
            _read("/tmp/repo/a.py"),
            _read("/tmp/repo/a.py"),
            _read("/tmp/repo/a.py"),
            _read("/tmp/repo/a.py"),
        )
        report = collect_policy_findings(
            [_detail("s1", calls=calls)],
            project_path=self.project,
            pricing=PricingConfig(),
        )
        finding = next(item for item in report.findings if item.key == "duplicate_reads")
        self.assertIn("`a.py`", finding.rule)
        self.assertIn("Most repeated reads", finding.evidence)

    def test_churn_hotspot_becomes_a_rule(self) -> None:
        path = "/tmp/repo/src/foo.py"
        edit = FileEdit(path, "update", 2, 1)
        details = [
            _detail("s1", calls=(_edit(path),), edits=(edit,)),
            _detail("s2", calls=(_edit(path),), edits=(edit,)),
            _detail("s3", calls=(_edit(path),), edits=(edit,)),
        ]
        keys = self._keys(details)
        self.assertIn("churn_hotspot", keys)

    def test_read_only_spend_becomes_a_rule(self) -> None:
        details = [
            _detail("s1", calls=(_read("/tmp/repo/a.py"),)),
            _detail("s2", calls=(_read("/tmp/repo/b.py"),)),
        ]
        keys = self._keys(details)
        self.assertIn("read_only_spend", keys)

    def test_failing_tool_becomes_a_rule(self) -> None:
        calls = (
            _error("bash", "exec:a"),
            _error("bash", "exec:b"),
            _error("bash", "exec:c"),
            _error("bash", "exec:d"),
        )
        keys = self._keys([_detail("s1", calls=calls)])
        self.assertIn("failing_tool", keys)

    def test_failing_subagent_becomes_a_rule(self) -> None:
        calls = (
            ToolCall("task", "agent", "agent:a", "error", subagent_type="explore"),
            ToolCall("task", "agent", "agent:b", "error", subagent_type="explore"),
        )
        keys = self._keys([_detail("s1", calls=calls)])
        self.assertIn("failing_subagent", keys)

    def test_clean_session_produces_no_findings(self) -> None:
        edit = FileEdit("/tmp/repo/src/a.py", "update", 1, 0)
        calls = (
            _edit("/tmp/repo/src/a.py"),
            ToolCall("bash", "exec", "exec:pytest", "completed", is_verification=True),
        )
        details = [_detail("s1", calls=calls, edits=(edit,))]
        report = collect_policy_findings(details, project_path=self.project, pricing=PricingConfig())
        self.assertEqual(report.findings, ())

    def test_policy_block_and_patch_are_idempotent_and_preserve_manual_text(self) -> None:
        calls = (
            _error("bash", "exec:pytest"),
            _error("bash", "exec:pytest"),
            _error("bash", "exec:pytest"),
            ToolCall("bash", "exec", "exec:pytest", "completed"),
        )
        report = collect_policy_findings(
            [_detail("s1", calls=calls)],
            project_path=self.project,
            pricing=PricingConfig(),
        )
        block = render_policy_block(report)
        self.assertIn(POLICY_START_MARKER, block)
        self.assertIn(POLICY_END_MARKER, block)
        self.assertIn("Evidence:", block)

        existing = "# Manual instructions\n\nKeep this.\n"
        merged = merge_policy_block(existing, block)
        self.assertIn("Keep this.", merged)
        self.assertIn(POLICY_START_MARKER, merged)
        self.assertEqual(merge_policy_block(merged, block), merged)

        with tempfile.TemporaryDirectory() as tmpdir:
            agents = Path(tmpdir) / "AGENTS.md"
            agents.write_text(existing, encoding="utf-8")
            dry_run = apply_policy(report, targets=[agents])
            self.assertTrue(dry_run[0].changed)
            self.assertEqual(agents.read_text(encoding="utf-8"), existing)

            written = apply_policy(report, write=True, targets=[agents])
            self.assertTrue(written[0].changed)
            content = agents.read_text(encoding="utf-8")
            self.assertIn("Keep this.", content)
            self.assertIn(POLICY_START_MARKER, content)

            again = apply_policy(report, write=True, targets=[agents])
            self.assertFalse(again[0].changed)

    def test_output_path_never_points_at_an_existing_agent_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            self.assertEqual(policy_output_path(root), root / "AGENTS.codex-stats.md")
            (root / "CLAUDE.md").write_text("# Claude\n", encoding="utf-8")
            self.assertEqual(policy_output_path(root), root / "CLAUDE.codex-stats.md")
            (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            self.assertEqual(policy_output_path(root), root / "AGENTS.codex-stats.md")
            self.assertEqual(policy_overwrite_targets(root), [root / "AGENTS.md", root / "CLAUDE.md"])

    def test_default_write_creates_new_file_and_leaves_agents_md_untouched(self) -> None:
        calls = (
            _error("bash", "exec:pytest"),
            _error("bash", "exec:pytest"),
            _error("bash", "exec:pytest"),
            ToolCall("bash", "exec", "exec:pytest", "completed"),
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            agents = root / "AGENTS.md"
            agents.write_text("# Manual\n", encoding="utf-8")
            report = collect_policy_findings(
                [_detail("s1", calls=calls, cwd=str(root))],
                project_path=root,
                pricing=PricingConfig(),
            )
            patches = apply_policy(report, write=True)
            self.assertEqual(patches[0].path, root / "AGENTS.codex-stats.md")
            self.assertTrue((root / "AGENTS.codex-stats.md").exists())
            self.assertEqual(agents.read_text(encoding="utf-8"), "# Manual\n")

    def test_overwrite_updates_existing_agent_file_only_when_requested(self) -> None:
        calls = (
            _error("bash", "exec:pytest"),
            _error("bash", "exec:pytest"),
            _error("bash", "exec:pytest"),
            ToolCall("bash", "exec", "exec:pytest", "completed"),
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            agents = root / "AGENTS.md"
            agents.write_text("# Manual\n", encoding="utf-8")
            report = collect_policy_findings(
                [_detail("s1", calls=calls, cwd=str(root))],
                project_path=root,
                pricing=PricingConfig(),
            )
            dry_run = apply_policy(report, overwrite=True)
            self.assertEqual(dry_run[0].path, agents)
            self.assertEqual(agents.read_text(encoding="utf-8"), "# Manual\n")

            apply_policy(report, write=True, overwrite=True)
            content = agents.read_text(encoding="utf-8")
            self.assertIn("# Manual", content)
            self.assertIn(POLICY_START_MARKER, content)
            self.assertFalse((root / "AGENTS.codex-stats.md").exists())

    def test_format_policy_report_is_readable(self) -> None:
        calls = (
            _error("bash", "exec:pytest"),
            _error("bash", "exec:pytest"),
            _error("bash", "exec:pytest"),
            ToolCall("bash", "exec", "exec:pytest", "completed"),
        )
        report = collect_policy_findings(
            [_detail("s1", calls=calls)],
            project_path=self.project,
            pricing=PricingConfig(),
        )
        text = format_policy_report(report, [], write=False)
        self.assertIn("Findings:", text)
        self.assertIn("Policy block:", text)
        self.assertIn("Dry run", text)

    def test_incomplete_marker_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            merge_policy_block(f"# Manual\n{POLICY_START_MARKER}\n", "block")


if __name__ == "__main__":
    unittest.main()
