from __future__ import annotations

import base64
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codex_stats.canvas import service
from codex_stats.canvas.comms import launch_config
from codex_stats.canvas.export import export_session
from codex_stats.canvas.inspector import database_messages, messages
from codex_stats.canvas.monitor import LiveIndex, SourceWatcher
from codex_stats.canvas.rollout import Rollout
from codex_stats.canvas.server import CanvasServer, _layout
from codex_stats.canvas.status import infer_canvas_status
from codex_stats.canvas.terminals import HARNESS, Terminals
from codex_stats.config import Paths, PricingConfig


class LiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(
            os.environ,
            {
                "HOME": tmp.name,
                "XDG_CACHE_HOME": tmp.name,
                "CODEX_HOME": tmp.name,
                "CODEX_STATS_OPENCODE_HOME": tmp.name,
                "CODEX_STATS_HERMES_HOME": tmp.name,
                "CODEX_STATS_CLAUDE_PROJECTS_DIR": str(self.home / "claude"),
                "CODEX_STATS_DSH_HOME": str(self.home / "dsh"),
                "CODEX_STATS_MAX_SESSIONS": "1",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.paths = Paths.discover()
        self.paths.output_dir.mkdir()
        self.now = datetime.now(UTC)

    def watcher(self, source):
        return SourceWatcher(source, self.paths, PricingConfig())

    def database(self, path):
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL")
        return db

    def export_detail(self, key, path):
        source, _, session_id = key.partition(":")
        return Mock(session=Mock(source=source, session_id=session_id, rollout_path=path),
                    cache_write_tokens=None, reasoning_output_tokens=None, model_tokens=(),
                    peak_context_tokens=None, compaction_events=(), file_edits=(), opencode_summary=None, tool_calls=())

    def export_row(self, key):
        return dict(id=key, title="Example", project_name="../../test", source_label="Example",
                    requests=2, total_tokens=1234, tool_count=1, tool_errors=0)

    def test_export_complete_dialogue_and_optional_raw_log(self):
        path = self.home / "test.jsonl"
        text = "x" * 5000 + "tail"
        prompt = json.dumps({"type": "user", "message": {"content": text}})
        path.write_text((prompt + "\n") * 31 + '{"type":"tool","input":"private"}\n')
        row = self.export_row("claude:example")
        detail = self.export_detail(row["id"], path)
        folder = export_session(row, detail, self.home, raw=False)
        self.assertEqual(folder.parent, self.home / "Downloads" / "Agenting Desk")
        self.assertEqual((folder / "conversation.txt").read_text().count(text), 31)
        self.assertNotIn("private", (folder / "conversation.txt").read_text())
        self.assertIn("1234", (folder / "usage.csv").read_text())
        self.assertFalse((folder / "events.jsonl").exists())
        second = export_session(row, detail, self.home, raw=True)
        self.assertNotEqual(folder, second)
        self.assertEqual((second / "events.jsonl").read_bytes(), path.read_bytes())
        with self.assertRaises(ValueError):
            export_session(row, detail, self.home / "other", raw=True)

    def test_database_conversation_filters_and_pagination(self):
        path = self.home / "opencode.db"
        db = self.database(path)
        db.execute("CREATE TABLE message(id,session_id,data,time_created)")
        db.execute("CREATE TABLE part(id,session_id,message_id,data,time_created)")
        db.execute("INSERT INTO message VALUES (1,'a',?,1)", (json.dumps({"role": "assistant"}),))
        for session, kind, synthetic in [
            ("a", "text", False),
            ("a", "reasoning", False),
            ("a", "text", True),
            ("b", "text", False),
        ]:
            data = json.dumps(dict(type=kind, synthetic=synthetic, text="hello"))
            db.execute("INSERT INTO part VALUES (1,?,1,?,1)", (session, data))
        db.execute("CREATE TABLE messages(id,session_id,role,content,timestamp)")
        db.executemany("INSERT INTO messages VALUES (?,'a','user',?,1)", [(i, str(i)) for i in range(32)])
        db.execute("INSERT INTO messages VALUES (33,'a','tool','hidden',1)")
        db.commit()
        self.assertEqual(database_messages("opencode", path, "a")["messages"], [{"role": "assistant", "text": "hello"}])
        for source, table in [("opencode", "part"), ("hermes", "messages")]:
            key = source + ":a"
            folder = export_session(self.export_row(key), self.export_detail(key, path), self.home, raw=True)
            rows = (folder / (table + ".jsonl")).read_text().splitlines()
            self.assertTrue(rows)
            self.assertTrue(all(json.loads(record)["session_id"] == "a" for record in rows))
            self.assertFalse((folder / "opencode.db").exists())
        page = database_messages("hermes", path, "a")
        self.assertEqual(page["before"], 2)
        self.assertEqual(page["messages"][-1]["text"], "31")
        older = database_messages("hermes", path, "a", page["before"])
        self.assertEqual([m["text"] for m in older["messages"]], ["0", "1"])

    @unittest.skipUnless(os.name == "posix", "Unix socket")
    def test_workspace_reconnection(self):
        server = CanvasServer(self.paths, "workspace", canvas_first=True)
        self.addCleanup(server.server_close)
        with service.listener(self.paths) as listener:
            thread = threading.Thread(target=server.run, args=(0.8, listener), daemon=True)
            thread.start()
            first, second = service.reconnect(self.paths), service.reconnect(self.paths)
            self.assertNotEqual(first, second)
            for url, status in [(first, 200), (first, 403), (second, 200)]:
                self.assertTrue(url.startswith(server.origin + "/#"))
                conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    conn.request("POST", "/session", url.split("#")[1], {"Origin": server.origin})
                    self.assertEqual(conn.getresponse().status, status)
                finally:
                    conn.close()
            thread.join(5)
            self.assertFalse(thread.is_alive())
        self.assertIsNone(service.reconnect(self.paths))

    def test_sqlite_wal_discovery_and_updates(self):
        db = self.database(self.home / "opencode.db")
        db.execute("""CREATE TABLE session(id, directory, model, cost, tokens_input, tokens_output,
            tokens_reasoning, tokens_cache_read, tokens_cache_write, time_created, time_updated,
            summary_files, summary_additions, summary_deletions, summary_diffs, parent_id)""")
        db.execute("CREATE TABLE message (session_id, data)")
        db.execute("CREATE TABLE part (session_id, data)")
        for key, parent in [("a", None), ("b", "a")]:
            db.execute(
                "INSERT INTO session VALUES (?, '/x', NULL, 0, 1, 2, 0, 0, 0, 1000, 2000, 0, 0, 0, 0, ?)", (key, parent)
            )
        db.commit()
        watcher = self.watcher("opencode")
        nodes = watcher.poll()
        self.assertEqual(len(nodes), 2)
        self.assertEqual(nodes["opencode:b"]["parent_id"], "opencode:a")
        self.assertIsNone(watcher.poll())
        db.execute("INSERT INTO message VALUES ('b', ?)", (json.dumps({"role": "user"}),))
        db.commit()
        self.assertEqual(watcher.poll()["opencode:b"]["requests"], 1)
        db.execute("ALTER TABLE message ADD COLUMN id")
        db.execute("ALTER TABLE message ADD COLUMN time_created")
        db.execute("ALTER TABLE session ADD COLUMN time_archived")
        stamp = int(self.now.timestamp() * 1000)
        db.execute("INSERT INTO message VALUES ('a', ?, '1', ?)", (json.dumps({"role": "assistant"}), stamp))
        db.commit()
        self.assertEqual(watcher.poll()["opencode:a"]["status"]["state"], "working")
        for finish, expected in [("tool-calls", "working"), ("stop", "done")]:
            payload = dict(role="assistant", finish=finish, time={"completed": stamp})
            db.execute("UPDATE message SET data=? WHERE id='1'", (json.dumps(payload),))
            db.commit()
            self.assertEqual(watcher.poll()["opencode:a"]["status"]["state"], expected)
        db.execute("INSERT INTO message VALUES ('a', ?, '2', ?)", (json.dumps({"role": "user"}), stamp + 1))
        db.commit()
        self.assertEqual(watcher.poll()["opencode:a"]["status"]["reason"], "user_message")
        db.execute("UPDATE session SET time_archived=? WHERE id='a'", (stamp + 2,))
        db.commit()
        self.assertIsNotNone(watcher.poll()["opencode:a"]["ended_at"])
        db.execute("DELETE FROM session WHERE id = 'b'")
        db.commit()
        self.assertNotIn("opencode:b", watcher.poll())

        db = self.database(self.home / "state.db")
        db.execute("""CREATE TABLE sessions(id, cwd, git_branch, git_repo_root, model, message_count,
            input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
            estimated_cost_usd, started_at, ended_at, last_activity_at, display_name, title,
            compression_ineffective_count)""")
        db.execute("INSERT INTO sessions (id,cwd,started_at,input_tokens) VALUES ('c','/x',1000,100)")
        db.commit()
        watcher = self.watcher("hermes")
        self.assertEqual(watcher.poll()["hermes:c"]["total_tokens"], 100)
        db.execute("UPDATE sessions SET input_tokens=120")
        db.commit()
        self.assertEqual(watcher.poll()["hermes:c"]["total_tokens"], 120)
        db.execute("CREATE TABLE messages(id, session_id, timestamp, role, tool_calls, finish_reason)")
        db.execute("INSERT INTO messages VALUES (1,'c',?,'assistant','[{}]','tool_calls')", (self.now.timestamp(),))
        db.commit()
        self.assertEqual(watcher.poll()["hermes:c"]["status"]["state"], "working")
        db.execute("INSERT INTO messages VALUES (2,'c',?,'assistant',NULL,'stop')", (self.now.timestamp(),))
        db.commit()
        self.assertEqual(watcher.poll()["hermes:c"]["status"]["reason"], "turn_completed")
        db.execute("UPDATE sessions SET ended_at=?", (self.now.timestamp(),))
        db.commit()
        self.assertEqual(watcher.poll()["hermes:c"]["status"]["reason"], "session_ended")

    def test_claude_nested_child_question_and_reply(self):
        folder = self.home / "claude/app/main/subagents"
        folder.mkdir(parents=True)
        child = folder / "agent-one.jsonl"
        question = {"type": "tool_use", "name": "AskUserQuestion", "id": "ask"}
        child.write_text(
            json.dumps(
                {
                    "type": "assistant",
                    "timestamp": self.now.isoformat(),
                    "cwd": "/x",
                    "message": {"content": [question]},
                }
            )
            + "\n"
        )
        watcher = self.watcher("claude")
        key = "claude:main:agent-one"
        node = watcher.poll()[key]
        self.assertEqual(node["status"]["state"], "waiting")
        self.assertEqual(node["parent_id"], "claude:main")
        with child.open("a") as out:
            out.write(
                json.dumps(
                    {
                        "type": "user",
                        "timestamp": self.now.isoformat(),
                        "message": {"content": [{"type": "tool_result", "tool_use_id": "ask", "content": "secret"}]},
                    }
                )
                + "\n"
            )
        self.assertEqual(watcher.poll()[key]["status"]["state"], "unknown")
        self.assertEqual(messages("claude", child, self.home)["messages"], [])
        child.unlink()
        self.assertEqual(watcher.poll(), {})

    def test_dsh_switch_generations(self):
        folder = self.home / "dsh/app/session"
        folder.mkdir(parents=True)
        watcher = self.watcher("dsh")
        self.assertEqual(watcher.poll(), {})
        for version, kind in [(3, "blocked"), (4, "completed")]:
            path = folder / f"session.v{version}.jsonl"
            events = [
                {"type": "session", "id": "s", "createdAt": int(self.now.timestamp() * 1000)},
                {"type": "user/message", "data": {"message": {"content": "hello"}}},
                {"type": "turn/end", "time": int(self.now.timestamp() * 1000), "data": {"reason": {"kind": kind}}},
            ]
            path.write_text("".join(json.dumps(row) + "\n" for row in events))
            node = watcher.poll()["dsh:s"]
            self.assertEqual(node["status"]["state"], "waiting" if version == 3 else "done")
            self.assertEqual(messages("dsh", path, self.home)["messages"][0]["text"], "hello")

    def test_unrelated_metadata_cannot_revive_stale_claude_tools(self):
        folder = self.home / "claude/app"
        folder.mkdir(parents=True)
        events = [
            {
                "type": "assistant",
                "timestamp": (self.now - timedelta(hours=2)).isoformat(),
                "message": {"content": [{"type": "tool_use", "name": "Read", "id": "read"}]},
            },
            {"type": "system", "timestamp": self.now.isoformat()},
        ]
        (folder / "main.jsonl").write_text("".join(json.dumps(row) + "\n" for row in events))
        self.assertEqual(self.watcher("claude").poll()["claude:main"]["status"]["state"], "unknown")

    def test_rollout_append_rotation_and_staleness(self):
        db = self.database(self.paths.state_db)
        db.execute("""CREATE TABLE threads(id, created_at, updated_at, cwd, model, model_provider,
                      tokens_used, rollout_path, git_branch, git_origin_url)""")
        path = self.home / "session.jsonl"
        db.execute("INSERT INTO threads VALUES ('abc',100,100,'/project',NULL,'codex',0,?,NULL,NULL)", (str(path),))
        db.commit()
        watcher = self.watcher("codex")
        event = {"timestamp": self.now.isoformat(), "type": "event_msg", "payload": {"type": "task_started"}}
        path.write_text("broken\n" + json.dumps(event) + "\n")
        self.assertEqual(watcher.poll()["codex:abc"]["status"]["state"], "working")
        db.execute("ALTER TABLE threads ADD COLUMN archived INTEGER DEFAULT 0")
        db.execute("UPDATE threads SET archived=1")
        db.commit()
        self.assertEqual(watcher.poll()["codex:abc"]["status"]["reason"], "session_ended")
        db.execute("UPDATE threads SET archived=0")
        db.commit()
        self.assertEqual(watcher.poll()["codex:abc"]["status"]["state"], "working")
        detail = watcher.records["abc"]
        status = infer_canvas_status(detail, activity_at=None, live_at=self.now + timedelta(minutes=3))
        self.assertEqual(status.state, "unknown")
        path.write_text('{"payload":{"type":"turn_failed"}}\n')
        self.assertEqual(watcher.poll()["codex:abc"]["status"]["state"], "failed")
        new = self.home / "new"
        new.write_text(json.dumps(dict(event, payload={"type": "task_complete"})) + "\n")
        new.replace(path)
        self.assertEqual(watcher.poll()["codex:abc"]["status"]["state"], "done")

        meta = {"type": "session_meta", "payload": {"source": {"subagent": {"other": "guardian"}}}}
        path.write_text(json.dumps(meta) + "\n")
        guardian = self.watcher("codex").poll()["codex:abc"]
        self.assertEqual(guardian["title"], "Guardian review")
        self.assertTrue(guardian["is_subagent"])
        self.assertIsNone(guardian["parent_id"])

    def test_repetition_is_argument_and_turn_specific(self):
        rollout = Rollout()
        for index in range(10):
            rollout.consume(
                {"type": "function_call", "name": "shell", "arguments": {"cmd": str(index)}},
                "response_item",
                self.now,
            )
        self.assertEqual(rollout.streak.count, 1)
        for index in range(10):
            args = '{"cmd":"secret","cwd":"repo"}' if index % 2 else {"cwd": "repo", "cmd": "secret"}
            rollout.consume({"type": "function_call", "name": "shell", "arguments": args}, "response_item", self.now)
            self.assertEqual(rollout.streak.count, index + 1)
        self.assertNotIn("secret", repr(rollout))
        rollout.consume({"type": "turn_started"}, "event_msg", self.now)
        self.assertEqual(rollout.streak.count, 0)
        for _ in range(10):
            rollout.consume({"type": "function_call", "name": "shell"}, "response_item", self.now)
        self.assertEqual(rollout.streak.count, 0)

    def test_claude_repeating_resets_and_unchanged_rows_are_reused(self):
        folder = self.home / "claude/app"
        folder.mkdir(parents=True)
        watcher = self.watcher("claude")
        path = folder / "loop.jsonl"

        def event(i):
            block = {"type": "tool_use", "name": "Bash", "id": str(i), "input": {"command": "private-check"}}
            return (
                json.dumps(
                    {
                        "type": "assistant",
                        "timestamp": self.now.isoformat(),
                        "cwd": "/repo",
                        "message": {"content": [block]},
                    }
                )
                + "\n"
            )

        path.write_text("".join(event(i) for i in range(9)))
        done = (
            json.dumps(
                {
                    "type": "assistant",
                    "timestamp": self.now.isoformat(),
                    "cwd": "/repo",
                    "message": {"stop_reason": "end_turn", "content": []},
                }
            )
            + "\n"
        )
        (folder / "done.jsonl").write_text(done)
        first = watcher.poll()
        self.assertEqual(first["claude:loop"]["status"]["state"], "working")
        with path.open("a") as stream:
            stream.write(event(9))
        second = watcher.poll()
        self.assertIs(first["claude:done"], second["claude:done"])
        status = second["claude:loop"]["status"]
        self.assertEqual(status["state"], "repeating")
        self.assertEqual(status["evidence"]["count"], 10)
        self.assertNotIn("private-check", json.dumps(second))
        with path.open("a") as stream:
            stream.write(done)
        self.assertEqual(watcher.poll()["claude:loop"]["status"]["state"], "done")

    def test_rollout_captures_first_user_title(self):
        r = Rollout()
        r.consume({"type": "user_message", "message": "Review the canvas layout"}, "event_msg", self.now)
        r.consume({"type": "user_message", "message": "Second request"}, "event_msg", self.now)
        self.assertEqual(r.title, "Review the canvas layout")

    def test_rollout_rejects_stale_turn_and_ignores_late_accounting(self):
        r = Rollout()
        for event in [
            {"type": "turn_started", "turn_id": "new"},
            {"type": "turn_completed", "turn_id": "old"},
        ]:
            r.consume(event, "event_msg", self.now)
        self.assertEqual(r.signal, "running")
        r.consume({"type": "turn_completed", "turn_id": "new"}, "event_msg", self.now)
        r.consume({"type": "token_count", "info": {"total_token_usage": {"total_tokens": 5}}}, "event_msg", self.now)
        self.assertEqual(r.signal, "turn_completed")
        self.assertEqual(r.usage["total_tokens"], 5)

    def test_history_is_bounded_and_only_returns_visible_messages(self):
        path = self.home / "messages"
        with path.open("w") as out:
            for i in range(35):
                out.write(
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": str(i)}}) + "\n"
                )
            out.write('{"type":"event_msg","payload":{"type":"agent_reasoning","message":"hidden"}}\n')
        recent = messages("codex", path, self.home)
        self.assertEqual(len(recent["messages"]), 30)
        self.assertEqual(recent["before"], 5)
        self.assertNotIn("hidden", str(recent))
        self.assertEqual(len(messages("codex", path, self.home, 5)["messages"]), 5)
        with self.assertRaises(ValueError):
            messages("codex", path, self.home / "other")

    def test_reconnect_sends_current_state_and_removes_missing_rows(self):
        index = LiveIndex(self.paths)
        index.rows = {"codex": {"old": {"id": "old"}}}
        version, first, data = index.changes({}, -1)
        self.assertEqual(data["reset"], ["codex"])
        index.rows = {"codex": {"new": {"id": "new"}}}
        index.version += 1
        _, _, data = index.changes(first, version)
        self.assertEqual(data["removed"], ["old"])
        self.assertEqual(data["upsert"], [{"id": "new"}])
        self.assertEqual(index.changes({}, -1)[2]["reset"], ["codex"])

    def test_task_team_handoffs_room_storage_and_review(self):
        registry = Terminals(LiveIndex(self.paths))
        request = registry.request
        key = request(dict(action="task-save", brief="Build task"))["id"]
        config = [
            dict(agent="claude", role="API"),
            dict(agent="opencode", role="UI"),
            dict(agent="codex", role="Check"),
        ]
        prompts = []

        def spawn(agent, directory, *args, brief, **kwargs):
            number = str(len(prompts))
            prompts.append(brief)
            terminal = Mock(token=number, session=None, connected=True)
            terminal.process.poll.return_value = None
            terminal.info = dict(id=number, name=agent, label=agent, directory=directory, project="test")
            return terminal

        def handoff(token, **args):
            return registry.rooms.rpc(
                token, dict(method="tools/call", params=dict(name="task_handoff", arguments=args))
            )["result"]

        with patch("codex_stats.canvas.terminals.Terminal", side_effect=spawn):
            request(
                dict(
                    action="start",
                    task=key,
                    brief="Build task",
                    name="codex",
                    directory=str(self.home),
                    model="",
                    team=config,
                )
            )
            room = request(dict(action="tasks"))[0]["team"]["room"]
            self.assertEqual(len(prompts), 1)
            self.assertTrue(handoff("0", summary="Missing assignment")["isError"])
            request(dict(action="comms", op="pause", room=room))
            self.assertTrue(handoff("0", summary="Plan", assignments='["a","b"]')["isError"])
            request(dict(action="comms", op="pause", room=room))
            self.assertNotIn("isError", handoff("0", summary="Plan", assignments='["Write API","Write UI"]'))
            self.assertIn("Write API", prompts[1])
            self.assertIn("Write UI", prompts[2])
            self.assertTrue(handoff("0", summary="Duplicate")["isError"])
            self.assertNotIn("isError", handoff("1", summary="API finished"))
            self.assertEqual(len(prompts), 3)
            self.assertNotIn("isError", handoff("2", summary="UI finished"))
            self.assertIn("API finished", prompts[3])
            self.assertIn("UI finished", prompts[3])
            self.assertNotIn("isError", handoff("3", summary="Approved"))
            self.assertTrue(all(s["state"] == "complete" for s in request(dict(action="tasks"))[0]["team"]["slots"]))
            self.assertEqual(len(prompts), 4)
            with patch("codex_stats.canvas.terminals.Terminal", side_effect=ValueError("Unavailable")):
                request(dict(action="task-add", id=key, role="Docs", agent="claude"))
            self.assertEqual(request(dict(action="tasks"))[0]["team"]["slots"][-1]["error"], "Unavailable")
            request(dict(action="task-retry", id=key))
            request(dict(action="task-retry", id=key))
            self.assertEqual(len(prompts), 5)
            self.assertIn("Approved", prompts[-1])
            for terminal in registry.items.values():
                terminal.info["started"] = self.now.isoformat()
            registry.index.rows["codex"] = {
                name: dict(id=name, project_key="test", is_subagent=False, created_at=self.now.isoformat(), title=title)
                for name, title in (("codex:lead", prompts[0]), ("codex:review", prompts[3]), ("codex:other", "Other"))
            }
            registry.link_sessions()
            self.assertEqual(registry.items["0"].session, "codex:lead")
            self.assertEqual(registry.items["3"].session, "codex:review")
            request(dict(action="comms", op="send", room=room, text="Hello team"))
        restored = Terminals(LiveIndex(self.paths))
        self.assertEqual(restored.rooms.rooms[room]["messages"][-1]["text"], "Hello team")
        self.assertFalse(restored.items)

    def test_workspace_backlog_launch_and_archive(self):
        registry = Terminals(LiveIndex(self.paths))
        request = registry.request
        for brief in ("   ", "a" * 8001, "bad\0text"):
            with self.assertRaises(ValueError):
                request(dict(action="task-save", brief=brief))
        key = request(dict(action="task-save", brief="Initial"))["id"]
        request(dict(action="task-save", id=key, brief="Updated"))
        start = dict(action="start", task=key, name="codex", directory=str(self.home), model="", brief="Initial")
        with patch("codex_stats.canvas.terminals.Terminal") as launch:
            with self.assertRaises(ValueError):
                request(start)
            launch.assert_not_called()
            start["brief"] = "Updated"
            launch.side_effect = ValueError("Offline")
            with self.assertRaises(ValueError):
                request(start)
            self.assertIsNone(request(dict(action="tasks"))[0]["terminal"])
            launch.side_effect = None
            launch.return_value.info = dict(id="term", directory=str(self.home), project="project")
            launch.return_value.session = "codex:fixture"
            request(start)
            self.assertEqual(launch.call_args.kwargs["brief"], "Updated")
            with self.assertRaises(ValueError):
                request(start)
            self.assertEqual(launch.call_count, 2)
        with self.assertRaises(ValueError):
            request(dict(action="task-delete", id=key))
        request(dict(action="task-done", id=key, done=True))
        saved = Terminals(LiveIndex(self.paths)).request(dict(action="tasks"))[0]
        self.assertEqual(saved["session"], "codex:fixture")
        self.assertTrue(saved["done"])
        request(dict(action="task-delete", id=key))
        self.assertEqual(request(dict(action="tasks")), [])

    @unittest.skipUnless(os.name == "posix", "PTY terminals require POSIX")
    def test_terminal_lifecycle_and_session_binding(self):
        index = LiveIndex(self.paths)
        terminals = Terminals(index)
        self.addCleanup(terminals.close)
        fake = self.home / "codex"
        fake.write_text('#!/bin/sh\n[ "$1" = login ] && exit 0\nread reply\necho "answer=$reply"\nread again\n')
        fake.chmod(0o700)
        launch = dict(action="start", name="codex", directory=str(self.home), model="test-model")
        with patch.dict(os.environ, {"PATH": str(self.home)}):
            with patch("codex_stats.canvas.terminals.HARNESS", {"codex": "Codex"}):
                self.assertEqual(terminals.request({"action": "options"})["tools"][0]["status"], "Signed in")
            with self.assertRaises(ValueError):
                terminals.request({**launch, "model": "--invalid"})
            info = terminals.request(launch)
        self.assertTrue(terminals.running())
        poll = dict(action="poll", cursors={})
        self.assertIsNone(terminals.request(poll)[0]["session"])
        row = dict(id="codex:live", project_key=info["project"], created_at=info["started"], is_subagent=False)
        index.rows["codex"] = {"codex:live": row, "codex:child": dict(row, id="codex:child", is_subagent=True)}
        index.version += 1
        terminals.request(dict(action="input", id=info["id"], data="yes\r", rows=24, cols=80))
        deadline = time.monotonic() + 5
        while True:
            current = terminals.request(poll)[0]
            if b"answer=yes" in base64.b64decode(current["data"]):
                break
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        self.assertEqual(current["session"], "codex:live")
        self.assertEqual(current["cols"], 80)
        for text, cursor in [("bad\rinput", current["cursor"]), ("late", current["cursor"] + 1)]:
            with self.assertRaises(ValueError):
                terminals.request(dict(action="follow-up", id=info["id"], text=text, cursor=cursor))
        terminals.request(dict(action="end", id=info["id"]))
        self.assertEqual(terminals.request(poll), [])

    def test_resume_requires_indexed_inactive_top_level_session_and_matching_folder(self):
        index = LiveIndex(self.paths)
        terminals = Terminals(index)
        identifier = "12345678-1234-1234-1234-123456789abc"
        for source in ("claude", "codex", "dsh", "hermes", "opencode"):
            if source == "opencode":
                identifier = "ses_d11223344556677889900"
            session = f"{source}:{identifier}"
            row = {"is_subagent": False, "status": {"state": "done"}}
            index.rows[source] = {session: row}
            index.directories[source] = {session: str(self.home)}
            launch = dict(action="start", name=source, directory=str(self.home), model="", session=session, resume=True)
            with patch("codex_stats.canvas.terminals.Terminal") as terminal:
                with self.assertRaises(ValueError):
                    terminals.request({**launch, "directory": "/"})
                row["is_subagent"] = True
                with self.assertRaises(ValueError):
                    terminals.request(launch)
                row["is_subagent"] = False
                row["status"]["state"] = "working"
                with self.assertRaises(ValueError):
                    terminals.request(launch)
                terminal.assert_not_called()
                row["status"]["state"] = "done"
                terminal.return_value.session = session
                terminals.request(launch)
                terminal.assert_called_once_with(source, str(self.home), "", identifier)
                with self.assertRaises(ValueError):
                    terminals.request(launch)

    def test_comms_launch_adapters(self):
        url = "http://127.0.0.1:1234/comms-mcp"
        for name in HARNESS:
            with self.subTest(name=name):
                env = {"CANVAS_COMMS_TOKEN": "synthetic-secret", "OPENCODE_CONFIG_CONTENT": '{"mcp":{"other":false}}'}
                args = launch_config(name, url, env, self.home)
                config = json.dumps(args)
                if name == "opencode":
                    config = env["OPENCODE_CONFIG_CONTENT"]
                    self.assertFalse(json.loads(config)["mcp"]["other"])
                elif name == "dsh":
                    self.assertEqual(args[0], "--patch")
                    config = Path(args[1]).read_text()
                elif name == "hermes":
                    self.assertTrue(os.access(env["CANVAS_COMMS_CLIENT"], os.X_OK))
                    self.assertIn("comms_read", env["HERMES_EPHEMERAL_SYSTEM_PROMPT"])
                    config = env["CANVAS_COMMS_URL"]
                self.assertIn(url, config)
                self.assertNotIn(env["CANVAS_COMMS_TOKEN"], config)

    def test_comms_join_after_launch_across_harnesses(self):
        registry = Terminals(LiveIndex(self.paths))
        registry.endpoint = "http://127.0.0.1:1234/comms-mcp"
        rooms = registry.rooms
        key = rooms.create("Test")
        for name in HARNESS:
            with self.subTest(name=name), patch("codex_stats.canvas.terminals.Terminal") as constructor:
                terminal = constructor.return_value
                terminal.info = {"id": name, "name": name, "label": HARNESS[name]}
                terminal.session = f"{name}:recorded"
                terminal.token = "secret-" + name
                terminal.process.poll.return_value = None
                registry.request(dict(action="start", name=name, directory=str(self.home), model=""))
                self.assertEqual(constructor.call_args.kwargs["endpoint"], registry.endpoint)
                read = dict(method="tools/call", params={"name": "comms_read"})
                self.assertTrue(rooms.rpc(terminal.token, read)["result"]["isError"])
                rooms.request(dict(op="move", room=key, member=terminal.session))
                rooms.rpc(
                    terminal.token,
                    dict(
                        method="tools/call",
                        params={"name": "comms_status", "arguments": {"task": "Working on " + name}},
                    ),
                )
        for terminal in registry.items.values():
            reply = rooms.rpc(terminal.token, read)["result"]
            view = json.loads(reply["content"][0]["text"])
            self.assertEqual({m["task"] for m in view["members"]}, {"Working on " + name for name in HARNESS})
            self.assertEqual(view["self"], "terminal:" + terminal.info["id"])

        with self.assertRaises(ValueError):
            rooms.request(dict(op="rename", room=key, name=" "))
        rooms.request(dict(op="clear", room=key))
        for terminal in registry.items.values():
            self.assertTrue(rooms.rpc(terminal.token, read)["result"]["isError"])
            terminal.stop.assert_not_called()
        rooms.request(dict(op="move", room=key, member="terminal:codex"))
        rooms.request(dict(op="delete", room=key))
        for terminal in registry.items.values():
            self.assertTrue(rooms.rpc(terminal.token, read)["result"]["isError"])
            terminal.stop.assert_not_called()

    def test_comms_mcp_isolation_and_membership(self):
        server = CanvasServer(self.paths, "")
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        rooms = server.terminals.rooms
        first = rooms.create("First")
        second = rooms.create("Second")
        for name in ("a", "b", "c"):
            terminal = Mock(token=name, info={"id": name, "label": name}, session=None, connected=False)
            terminal.process.poll.return_value = None
            server.terminals.items[name] = terminal
            rooms.move("terminal:" + name, first)

        def call(token, tool, **args):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                body = dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name=tool, arguments=args))
                conn.request("POST", "/comms-mcp", json.dumps(body), {"Authorization": "Bearer " + token})
                response = conn.getresponse()
                if response.status != 200:
                    return response.status
                result = json.loads(response.read())["result"]
                return None if result.get("isError") else json.loads(result["content"][0]["text"])
            finally:
                conn.close()

        self.assertEqual(call("unknown", "comms_read"), 403)
        self.assertTrue(call("a", "comms_send", text="handoff", to="terminal:b")["ok"])
        self.assertEqual(call("b", "comms_read")["messages"][0]["text"], "handoff")
        self.assertEqual(call("c", "comms_read")["messages"], [])
        call("a", "comms_status", task="edit", files="api.py")
        self.assertEqual(call("b", "comms_status", task="review", files="api.py")["overlaps"], ["api.py"])
        rooms.move("terminal:b", second)
        self.assertEqual(call("b", "comms_read")["messages"], [])
        self.assertIsNone(call("a", "comms_send", text="private", to="terminal:b"))
        rooms.request(dict(op="send", room=first, to="terminal:c", text="Check this"))
        self.assertEqual([m["text"] for m in call("a", "comms_read")["messages"]], ["handoff"])
        self.assertNotIn("retrieved", rooms.rooms[first]["messages"][-1])
        for _ in range(2):
            message = call("c", "comms_read")["messages"][-1]
            self.assertNotIn("retrieved", message)
        self.assertEqual(rooms.rooms[first]["messages"][-1]["retrieved"], ["terminal:c"])
        rooms.request(dict(op="pause", room=first))
        self.assertIsNone(call("a", "comms_read"))
        rooms.move("terminal:b", "")
        self.assertIsNone(call("b", "comms_read"))

    def test_live_search_clear_and_report_refresh(self):
        shell = "<div data-canvas-mount></div>"
        server = CanvasServer(self.paths, shell, canvas_first=True, background_report=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(server.history.clear)

        def post(route, data=None, **extra):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            headers = {"Cookie": server.cookie, "Origin": server.origin, "X-Canvas": route, **extra}
            try:
                conn.request("POST", server.prefix + route, json.dumps(data), headers)
                response = conn.getresponse()
                return response.status, response.read()
            finally:
                conn.close()

        search = dict(action="history-search", query="local")
        self.assertEqual(post("terminal", search, Origin="https://example.org")[0], 403)
        self.assertIsNone(server.history.db)
        self.assertEqual(json.loads(post("terminal", search)[1])["total"], 0)
        self.assertIsNotNone(server.history.db)
        self.assertEqual(post("terminal", dict(action="history-clear")), (200, b"{}"))
        self.assertIsNone(server.history.db)
        self.assertIn("error", json.loads(post("terminal", dict(action="history-search", query=""))[1]))
        self.assertEqual(post("refresh", **{"X-Canvas": "terminal"})[0], 403)
        with server.refresh_lock:
            self.assertEqual(post("refresh")[0], 409)
        with (
            patch("codex_stats.cli._build_dashboard") as build,
            patch("codex_stats.cli._start_leaderboard", return_value=None),
            patch("codex_stats.display.format_dashboard_html", return_value=shell) as render,
            patch("codex_stats.cli._write_dashboard_output") as write,
        ):
            initial = {"X-Initial-Report": "1"}
            self.assertEqual(post("refresh", **initial)[0], 200)
            self.assertIn(b"data-live", server.dashboard())
            self.assertFalse(server.loading_report)
            write.assert_called_once_with(shell, self.paths.dashboard_file)
            self.assertEqual(post("refresh", **initial)[0], 200)
            build.assert_called_once()
            render.side_effect = ValueError("temporary failure")
            self.assertEqual(post("refresh")[0], 500)
            self.assertFalse(server.refresh_lock.locked())
            render.side_effect = None
            self.assertEqual(post("refresh")[0], 200)
            write.assert_called_once()

    def test_private_server_handshake_layout_and_idle_shutdown(self):
        server = CanvasServer(self.paths, "<div data-canvas-mount></div>", canvas_first=True)
        thread = threading.Thread(target=server.run, args=(0.6,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)

        def request(method, route, body=None, **headers):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                conn.request(method, route, body, headers)
                response = conn.getresponse()
                return response.status, response.read()
            finally:
                conn.close()

        route = server.prefix
        key = server.launch_key
        self.assertEqual(request("GET", route)[0], 404)
        self.assertEqual(request("POST", "/session", key, Origin="https://example.com")[0], 403)
        self.assertEqual(request("POST", "/session", key, Origin=server.origin)[0], 200)
        self.assertEqual(request("POST", "/session", key, Origin=server.origin)[0], 403)
        headers = {"Cookie": server.cookie, "Origin": server.origin, "X-Canvas": "layout"}
        self.assertEqual(request("GET", route, Host="bad.invalid", **headers)[0], 404)
        self.assertEqual(request("GET", route + "messages?id=unknown", **headers)[0], 404)
        self.assertIn(b"data-live", request("GET", route, **headers)[1])
        self.assertEqual(request("PUT", route + "layout", b"{}", **headers)[0], 400)
        export = route + "export-session"
        self.assertEqual(request("POST", export, b"{}", **headers)[0], 403)
        export_headers = {**headers, "X-Canvas": "export-session"}
        status, result = request("POST", export, b'{"id":"codex:missing","raw":true}', **export_headers)
        self.assertEqual(status, 200)
        self.assertIn("error", json.loads(result))
        self.assertFalse((self.home / "Downloads").exists())
        terminal = route + "terminal"
        poll = b'{"action":"poll","cursors":{}}'
        control = {**headers, "X-Canvas": "terminal"}
        self.assertEqual(request("POST", terminal, poll, **headers)[0], 403)
        for field in ("Cookie", "Origin", "X-Canvas"):
            self.assertEqual(request("POST", terminal, poll, **{**control, field: "invalid"})[0], 403)
        self.assertEqual(request("POST", terminal, poll, **control), (200, b"[]"))
        bad = json.dumps(dict(action="start", name="/bin/sh", directory=str(self.home), model=""))
        self.assertIn("error", json.loads(request("POST", terminal, bad, **control)[1]))
        data = b'{"version":1,"positions":{"session:a":{"x":1,"y":2}}}'
        self.assertEqual(request("PUT", route + "layout", data, **headers)[0], 200)
        self.assertIn(b"data-layout", request("GET", route, **headers)[1])
        prefs = {**headers, "X-Canvas": "preferences"}
        self.assertEqual(request("PUT", route + "preferences", b'{"other":"x"}', **prefs)[0], 400)
        self.assertEqual(request("PUT", route + "preferences", b'{"stats.view":"projects"}', **prefs)[0], 200)
        self.assertIn(b"data-preferences", request("GET", route, **headers)[1])
        with CanvasServer(self.paths, "<div data-canvas-mount></div>") as reopened:
            self.assertIn(b"projects", reopened.dashboard())
        self.assertEqual(_layout(server.layout.read_bytes()), json.loads(data))
        thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertTrue(server.index.stop.is_set())


if __name__ == "__main__":
    unittest.main()
