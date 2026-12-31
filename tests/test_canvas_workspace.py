import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from codex_stats import desktop
from codex_stats.canvas import history, local_tools, tasks, teams, terminals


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

    def test_desktop_geometry_and_private_start(self):
        webview = MagicMock()
        webview.screens = [SimpleNamespace(x=0, y=0, width=1920, height=1080)]
        window = webview.create_window.return_value
        window.width, window.height, window.x, window.y = 1100, 700, 90, 100
        target = "http://127.0.0.1:1234/"
        ready = self.root / "ready"

        def start(url):
            window.events = MagicMock()
            events = window.events
            loaded, closing = events.loaded, events.closing
            with patch.dict(
                os.environ,
                {
                    "XDG_CACHE_HOME": str(self.root),
                    "CODEX_STATS_WINDOW_READY": str(ready),
                    "CODEX_STATS_WINDOW_TARGET": url,
                },
            ):
                desktop.worker()
            loaded.__iadd__.call_args.args[0]()
            closing.__iadd__.call_args.args[0]()
            return webview.create_window.call_args.kwargs

        with patch.dict(sys.modules, {"webview": webview}), patch.object(sys, "platform", "linux"):
            self.assertIsNone(start(target)["x"])
            self.assertTrue(ready.is_file())
            saved = start(target)
            self.assertEqual([saved[k] for k in ("width", "height", "x", "y")], [1100, 700, 90, 100])
            webview.screens = []
            self.assertIsNone(start(target)["x"])
            with self.assertRaises(ValueError):
                start("http://example.com")
            webview.create_window.return_value = None
            with self.assertRaises(RuntimeError):
                start(target)

    def test_workspace_actions_and_project_picker(self):
        self.index.paths.dashboard_file = self.root / "dashboard.html"
        registry = terminals.Terminals(self.index)
        self.record("codex:test")
        detail = self.index.details["codex"]["codex:test"]
        detail.session.git_branch = "work"
        detail.tool_calls = [
            SimpleNamespace(
                is_file_edit=True,
                file_path="app/login.py",
                name="test",
                verb="pytest",
                is_verification=True,
                is_error=True,
                status="error",
            )
        ]
        data = registry.request(dict(action="session-context", session="codex:test"))
        self.assertEqual(data["files"], ["app/login.py"])
        self.assertEqual(data["checks"], [["pytest", "error"]])
        self.assertEqual(data["errors"], ["test"])
        self.assertEqual(registry.request(dict(action="overlaps")), {})
        self.assertEqual(registry.request(dict(action="conflicts", directory=str(self.root)))["agents"], ["Codex"])
        with patch.object(terminals, "executable", side_effect=lambda name: name == "codex"):
            options = registry.request(dict(action="quick-options"))
            self.assertIn(str(self.root), options["projects"])
            self.assertEqual([t["name"] for t in options["tools"]], ["codex"])
        (self.root / "project").mkdir()
        (self.root / ".hidden").mkdir()
        self.assertEqual(registry.request(dict(action="folders", directory=str(self.root)))["folders"], ["project"])
        with self.assertRaises(ValueError):
            registry.request(dict(action="folders", directory="relative"))
        with patch("subprocess.Popen") as run, patch("shutil.which", return_value="/bin/code"):
            registry.request(dict(action="open-project", directory=str(self.root), editor="code"))
            self.assertEqual(run.call_args.args[0], ["/bin/code", str(self.root.resolve())])
            with patch.object(sys, "platform", "linux"):
                local_tools.open_project(str(self.root), "folder")
                self.assertEqual(run.call_args.args[0][0], "xdg-open")
            with self.assertRaises(ValueError):
                local_tools.open_project(str(self.root), "unknown")
        with patch("shutil.which", return_value=None), self.assertRaises(ValueError):
            local_tools.open_project(str(self.root), "cursor")
        with self.assertRaises(ValueError):
            registry.request(dict(action="attachment", name="empty", data=""))
        result = registry.request(dict(action="attachment", name="example.unknown", data="YWJj"))
        self.assertEqual(Path(result["path"]).suffix, ".txt")
        self.assertEqual(Path(result["path"]).read_bytes(), b"abc")

    def test_worktree_review_and_archive(self):
        repo = self.root / "repo"
        repo.mkdir()

        def git(*args):
            subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)

        git("init", "-q")
        file = repo / "example.txt"
        file.write_text("start\n")
        git("add", "example.txt")
        git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "example",
        )
        db_path = self.root / "tasks.sqlite3"
        key = tasks.request(db_path, dict(action="task-save", brief="Worktree test"))["id"]
        with patch.object(Path, "home", return_value=self.root):
            directory, branch, base = teams.worktree(str(repo), key)
            with self.assertRaises(ValueError):
                teams.worktree("relative", key)
            with self.assertRaises(ValueError):
                teams.worktree(str(self.root), key)
        self.assertTrue(branch.startswith("workspace/"))
        (Path(directory) / "example.txt").write_text("change\n")
        with tasks.database(db_path) as db:
            db.execute("UPDATE tasks SET directory=?,terminal=? WHERE id=?", (directory, "terminal", key))
            db.execute("INSERT INTO teams VALUES(?,?)", (key, json.dumps({"base": base})))
        diff = tasks.request(db_path, dict(action="task-changes", id=key))
        self.assertIn("+change", diff["diff"])
        self.assertEqual(file.read_text(), "start\n")
        tasks.request(db_path, dict(action="task-done", id=key, done=True))
        self.assertEqual(tasks.request(db_path, dict(action="tasks"))[0]["done"], 1)
        tasks.request(db_path, dict(action="task-delete", id=key))
        with self.assertRaises(ValueError):
            tasks.request(db_path, dict(action="task-changes", id=key))
        with self.assertRaises(ValueError):
            tasks.changes(str(self.root))
