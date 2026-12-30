import base64
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from codex_stats.canvas import history, local_tools, tasks


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / "log.jsonl"
        self.index = SimpleNamespace(
            condition=threading.Condition(),
            paths=SimpleNamespace(codex_home=self.root),
            rows={"codex": {}},
            details={"codex": {}},
            directories={"codex": {}},
        )
        self.search = history.History()
        self.addCleanup(self.search.clear)

    def record(self, key, project="one", revision=1):
        self.index.rows["codex"][key] = dict(
            project_key=project,
            updated_at="today",
            revision=revision,
            status={"state": "working"},
            source_label="Codex",
            is_subagent=False,
        )
        self.index.directories["codex"][key] = str(self.root)
        self.index.details["codex"][key] = SimpleNamespace(
            session=SimpleNamespace(rollout_path=self.log, cwd=str(self.root)),
            file_edits=[SimpleNamespace(path="app/login.py")],
            tool_calls=[],
        )

    def test_history_batches_exclusions_changes_and_clear(self):
        self.log.write_text(
            json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "help me fix widgets"}})
        )
        for i in range(13):
            self.record(f"codex:{i}")
        self.record("codex:other", "two")
        body = dict(query="widgets", exclude=["two"])
        self.assertEqual(self.search.search(self.index, body)["indexed"], 12)
        self.assertEqual(len(self.search.search(self.index, body)["hits"]), 13)
        self.log.write_text("")
        self.record("codex:0", revision=2)
        self.assertEqual(len(self.search.search(self.index, body)["hits"]), 12)
        self.assertEqual(len(self.search.search(self.index, dict(query="login.py"))["hits"]), 14)
        self.assertEqual(self.search.search(self.index, dict(query="login.py", exclude=["one", "two"]))["total"], 0)
        self.search.clear()
        self.assertIsNone(self.search.db)

    def test_overlaps_require_two_active_editors(self):
        self.record("codex:one")
        self.record("codex:two")
        self.assertEqual(local_tools.overlaps(self.index), {"codex:one": 1, "codex:two": 1})
        self.index.rows["codex"]["codex:two"]["status"]["state"] = "done"
        self.assertFalse(local_tools.overlaps(self.index))

    def test_untrusted_transcript_and_nonmessage(self):
        self.log.write_text(json.dumps({"type": "response_item", "payload": {"type": "reasoning", "text": "sentinel"}}))
        self.record("codex:0")
        self.assertFalse(self.search.search(self.index, dict(query="sentinel"))["hits"])
        self.index.paths.codex_home = self.root / "another"
        self.record("codex:0", revision=2)
        self.assertEqual(self.search.search(self.index, dict(query="login"))["skipped"], 1)

    def test_editor_scope_and_attachments(self):
        with patch("subprocess.Popen") as run:
            with self.assertRaises(ValueError):
                local_tools.open_project(str(self.root), "code", "../outside")
            run.assert_not_called()
        body = dict(name="../../sample.png", data=base64.b64encode(b"example").decode())
        path = Path(local_tools.attachment(self.root, body)["path"])
        self.assertEqual(path.parent, self.root / "attachments")
        self.assertEqual(path.read_bytes(), b"example")

    def test_clean_baseline_and_conflict_detection(self):
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=self.root)

        git("init", "-q")
        self.log.write_text("before\n")
        git("add", "log.jsonl")
        git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "base",
        )
        base = tasks.start_commit(str(self.root))
        self.assertEqual(base, git("rev-parse", "HEAD").decode().strip())
        self.log.write_text("after\n")
        self.assertFalse(tasks.start_commit(str(self.root)))
        self.assertIn("+after", tasks.changes(str(self.root), base)["diff"])
        self.record("codex:one")
        registry = SimpleNamespace(index=self.index, items={}, lock=threading.Lock())
        self.assertEqual(local_tools.conflicts(registry, str(self.root / "subdir"))["agents"], ["Codex"])
