from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codex_stats.canvas import build_canvas_snapshot, empty_canvas_snapshot
from codex_stats.canvas.rollout import Rollout
from codex_stats.canvas.status import infer_canvas_status
from codex_stats.config import Paths, PricingConfig
from codex_stats.display import format_dashboard_html
from codex_stats.ingest import get_session_details
from codex_stats.models import (
    CACHED_SEPARATE,
    TOOL_CATEGORY_EDIT,
    TOOL_CATEGORY_EXEC,
    TOOL_STATUS_COMPLETED,
    DashboardData,
    SessionDetails,
    SessionRecord,
    SourceHealth,
    ToolCall,
    make_session_title,
)

NOW = datetime(2026, 12, 15, 12, tzinfo=UTC)


def session(
    *,
    session_id: str = "thread-42",
    project: str = "codex-stats",
    source: str = "codex",
    days_ago: int = 0,
    tool_calls: tuple[ToolCall, ...] = (),
) -> SessionDetails:
    created = NOW - timedelta(days=days_ago)
    return SessionDetails(
        session=SessionRecord(
            session_id=session_id,
            created_at=created,
            updated_at=created,
            cwd=f"/tmp/{project}",
            model="gpt-5.4",
            model_provider="openai",
            tokens_used=9_400,
            rollout_path=Path(f"/tmp/{session_id}.jsonl"),
            git_branch="main",
            git_origin_url=None,
            source=source,
        ),
        request_count=4,
        input_tokens=5_000,
        output_tokens=2_000,
        cached_input_tokens=1_000,
        reasoning_output_tokens=0,
        total_tokens_from_rollout=9_400,
        started_at=created,
        token_accounting=CACHED_SEPARATE,
        tool_calls=tool_calls,
    )


class CanvasSnapshotTest(unittest.TestCase):
    def test_context_readings_and_compaction_in_live_and_saved_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rollout.jsonl"
            record = replace(session().session, rollout_path=path)
            tail = Rollout()
            events = [
                ({"type": "token_count", "info": {"model_context_window": 10000,
                  "last_token_usage": {"input_tokens": 8000}}}, (8000, 10000, 0)),
                ({"type": "context_compacted"}, (None, None, 1)),
                ({"type": "token_count", "info": {"last_token_usage": {"input_tokens": 500}}}, (None, None, 1)),
            ]
            for payload, expected in events:
                with path.open("a") as stream:
                    stream.write(json.dumps({"type": "event_msg", "payload": payload}) + "\n")
                tail.read(path)
                for detail in (tail.details(record), get_session_details(Paths.discover(), record)):
                    row = build_canvas_snapshot([detail], generated_at=NOW).sessions[0]
                    self.assertEqual((row.context_used, row.context_limit, row.compactions), expected)

    def test_rollout_cache_only_rereads_changes(self):
        from codex_stats.state import IngestCache

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            records = [replace(session(session_id=str(i)).session, rollout_path=root / str(i)) for i in range(2)]
            for record in records:
                record.rollout_path.write_text("{}\n")
            with patch("codex_stats.ingest.iter_sessions", return_value=records):
                cache = IngestCache(root)
                cache.codex_sessions(Paths.discover())
                cache.save()
                records[0].rollout_path.write_text("{}\n{}\n")
                with patch("codex_stats.ingest.get_session_details", wraps=get_session_details) as read:
                    self.assertEqual(len(IngestCache(root).codex_sessions(Paths.discover())), 2)
                    self.assertEqual(read.call_count, 1)
                    self.assertEqual(read.call_args.args[1], records[0])


    def test_verification_after_an_edit_does_not_complete_the_turn(self) -> None:
        edit = ToolCall(
            name="apply_patch",
            category=TOOL_CATEGORY_EDIT,
            fingerprint="edit-1",
            status=TOOL_STATUS_COMPLETED,
        )
        verify = ToolCall(
            name="exec_command",
            category=TOOL_CATEGORY_EXEC,
            fingerprint="verify-1",
            status=TOOL_STATUS_COMPLETED,
            verb="python -m unittest",
            is_verification=True,
        )
        status = infer_canvas_status(
            session(tool_calls=(edit, verify)),
            activity_at="2026-12-15T12:00:00Z",
        )
        self.assertEqual(status.state, "unknown")
        self.assertEqual(status.reason, "insufficient_evidence")

    def test_turn_and_parent_metadata_in_rollout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rollout.jsonl"
            record = replace(session(session_id="child").session, rollout_path=path)
            meta = {
                "type": "session_meta",
                "payload": {
                    "source": {
                        "subagent": {
                            "thread_spawn": {"parent_thread_id": "parent"},
                        }
                    }
                },
            }
            path.write_text(json.dumps(meta) + "\nnull\n{broken\n", encoding="utf-8")
            for event, turn, expected in [
                ("task_started", "first", "unknown"),
                ("task_complete", "first", "done"),
                ("task_started", "second", "unknown"),
                ("task_complete", "first", "unknown"),
                ("turn_failed", "second", "failed"),
                ("turn_aborted", "second", "unknown"),
            ]:
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(
                        json.dumps(
                            {
                                "type": "event_msg",
                                "timestamp": NOW.isoformat(),
                                "payload": {"type": event, "turn_id": turn},
                            }
                        )
                        + "\n"
                    )
                child = get_session_details(Paths.discover(), record)
                snapshot = build_canvas_snapshot([child, session(session_id="parent")], generated_at=NOW)
                node = next(item for item in snapshot.sessions if item.id == "codex:child")
                self.assertEqual(node.parent_id, "codex:parent")
                self.assertTrue(node.is_subagent)
                self.assertEqual(node.status.state, expected, event)

    def test_guardian_parent_in_live_and_saved_reports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "guardian.jsonl"
            record = replace(session(session_id="review").session, rollout_path=path)
            for value, expected in [("parent", "codex:parent"), ("  ", None), (42, None), (None, None)]:
                payload = {"source": {"subagent": {"other": "guardian"}}, "parent_thread_id": value}
                path.write_text(json.dumps({"type": "session_meta", "payload": payload}) + "\n")
                live = Rollout()
                live.consume(payload, "session_meta", NOW)
                self.assertTrue(live.guardian_review)
                self.assertEqual(live.parent, "parent" if expected else None)
                review = get_session_details(Paths.discover(), record)
                snapshot = build_canvas_snapshot([review, session(session_id="parent")], generated_at=NOW)
                node = next(item for item in snapshot.sessions if item.id == "codex:review")
                self.assertEqual(node.parent_id, expected)
                self.assertEqual(node.relationship_evidence, "guardian_review" if expected else None)
                self.assertTrue(node.is_subagent)

    def test_reject_cycles_and_duplicate_parents(self) -> None:
        left = replace(session(session_id="left"), parent_session_id="right")
        right = replace(session(session_id="right"), parent_session_id="left")
        for rows in ([left, right], [left, right, right], [replace(left, parent_session_id="left")]):
            snapshot = build_canvas_snapshot(rows, generated_at=NOW)
            self.assertFalse(any(item.parent_id for item in snapshot.sessions))

    def test_use_report_total_even_when_breakdown_is_missing(self) -> None:
        detail = replace(session(), input_tokens=None, cached_input_tokens=None, output_tokens=None)
        snapshot = build_canvas_snapshot([detail], generated_at=NOW, pricing=PricingConfig())
        node = snapshot.sessions[0]
        self.assertEqual(node.total_tokens, 9400)
        self.assertIsNone(node.input_tokens)
        self.assertIsNone(node.cost_usd)
        self.assertNotIn(detail.session.project_key, json.dumps(snapshot.to_dict()))

    def test_failed_tool_does_not_become_a_failure_status(self) -> None:
        failed = ToolCall(
            name="exec_command",
            category=TOOL_CATEGORY_EXEC,
            fingerprint="failure-1",
            status="error",
            verb="npm test",
            is_verification=True,
        )
        status = infer_canvas_status(session(tool_calls=(failed, failed)), activity_at=None)
        self.assertEqual(status.state, "unknown")
        self.assertEqual(status.reason, "insufficient_evidence")

    def test_snapshot_is_allowlisted_and_project_labels_are_distinct(self) -> None:
        first = session(session_id="thread-42", project="codex-stats")
        second = session(session_id="thread-43", project="codex-stats", source="claude")
        first = replace(
            first,
            session=replace(first.session, cwd="/one/codex-stats"),
        )
        second = replace(
            second,
            session=replace(second.session, cwd="/two/codex-stats"),
        )
        health = [
            SourceHealth("codex", "Codex", True, "~/.codex", 1),
            SourceHealth("claude", "Claude Code", True, "~/.claude", 1),
        ]
        snapshot = build_canvas_snapshot(
            [first, second],
            generated_at=NOW,
            pricing=PricingConfig(),
            source_health=health,
            coverage_note="Newest 2,000 sessions per source",
        )
        payload = snapshot.to_dict()
        self.assertEqual(
            {item["project_name"] for item in payload["sessions"]},
            {
                "one/codex-stats",
                "two/codex-stats",
            },
        )
        self.assertEqual(
            {item["id"] for item in payload["sessions"]},
            {
                "codex:thread-42",
                "claude:thread-43",
            },
        )
        self.assertTrue(all(item["parent_id"] is None for item in payload["sessions"]))
        self.assertTrue(all(item["status"]["state"] == "unknown" for item in payload["sessions"]))
        self.assertNotIn("rollout_path", json.dumps(payload))
        self.assertNotIn("prompt", json.dumps(payload))
        self.assertEqual(payload["coverage_note"], "Newest 2,000 sessions per source")

    def test_cost_basis_distinguishes_recorded_and_estimated(self) -> None:
        recorded = session(session_id="recorded")
        recorded = replace(recorded, recorded_cost_usd=0.42)
        estimated = session(session_id="estimated")
        snapshot = build_canvas_snapshot(
            [recorded, estimated],
            generated_at=NOW,
            pricing=PricingConfig(),
        )
        by_id = {item.id: item for item in snapshot.sessions}
        self.assertEqual(by_id["codex:recorded"].cost_basis, "recorded")
        self.assertEqual(by_id["codex:estimated"].cost_basis, "estimated")

    def test_recorded_title_becomes_the_canvas_title(self) -> None:
        titled = replace(
            session(session_id="SF3phe", source="opencode"),
            title="Analyze duel animation (@explore subagent)",
        )
        snapshot = build_canvas_snapshot([titled], generated_at=NOW, pricing=PricingConfig())
        self.assertEqual(snapshot.sessions[0].title, "Analyze duel animation (@explore subagent)")

    def test_derived_title_skips_harness_noise(self) -> None:
        value = [
            {"type": "input_text", "text": "<environment_context>\n<cwd>/tmp</cwd>"},
            {"type": "input_text", "text": "# Review the canvas layout\n"},
        ]
        titled = replace(session(session_id="thread-44"), title=make_session_title(value))
        snapshot = build_canvas_snapshot([titled], generated_at=NOW, pricing=PricingConfig())
        self.assertEqual(snapshot.sessions[0].title, "Review the canvas layout")

    def test_empty_snapshot_still_explains_itself(self) -> None:
        snapshot = empty_canvas_snapshot(generated_at=NOW)
        self.assertEqual(snapshot.mode, "snapshot")
        self.assertEqual(snapshot.sessions, ())
        self.assertIn("No sessions", snapshot.relationship_note)


class CanvasDisplayTest(unittest.TestCase):
    def test_fourth_view_embeds_bundle_and_snapshot(self) -> None:
        snapshot = build_canvas_snapshot(
            [session()],
            generated_at=NOW,
            pricing=PricingConfig(),
        )
        html = format_dashboard_html(DashboardData(generated_at=NOW, canvas=snapshot.to_dict()))
        self.assertIn('data-view-button="canvas"', html)
        self.assertIn("data-canvas-mount", html)
        self.assertIn("mountAgentCanvas", html)
        self.assertIn("codex:thread-42", html)
        self.assertIn("            active,\n", html)
        self.assertEqual(html.count("<script"), html.count("</script>"))

    def test_generated_bundle_is_browser_safe(self) -> None:
        bundle = Path(__file__).resolve().parents[1] / "src/codex_stats/canvas.js"
        text = bundle.read_text(encoding="utf-8")
        self.assertNotIn("process.env.NODE_ENV", text)
        self.assertIn("window.mountAgentCanvas", text)

    def test_saved_report_omits_conversation_text_and_secrets(self) -> None:
        marker = "SYNTHETIC-PRIVATE-MARKER-9f3a"
        item = session(
            tool_calls=(
                ToolCall(
                    name="exec_command",
                    category=TOOL_CATEGORY_EXEC,
                    fingerprint="secret-1",
                    verb=marker,
                ),
            )
        )
        snapshot = build_canvas_snapshot([item], generated_at=NOW, pricing=PricingConfig())
        html = format_dashboard_html(DashboardData(generated_at=NOW, canvas=snapshot.to_dict()))
        self.assertNotIn(marker, html)


if __name__ == "__main__":
    unittest.main()
