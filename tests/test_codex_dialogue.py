from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codex_stats.canvas.codex_control import _request
from codex_stats.canvas.inspector import messages
from codex_stats.canvas.rollout import Rollout
from codex_stats.ingest import _read_rollout


class DialogueTests(unittest.TestCase):
    def test_modern_and_legacy_messages_are_counted_once(self):
        def response(role, text, **kwargs):
            return dict(
                type="response_item",
                payload=dict(
                    type="message",
                    role=role,
                    content=[dict(type="input_text" if role == "user" else "output_text", text=text)],
                    **kwargs,
                ),
            )

        def event(kind, **kwargs):
            return dict(type="event_msg", payload=dict(type=kind, **kwargs))

        def item(kind, text):
            return event("item_completed", item=dict(type=kind, content=[dict(type="Text", text=text)]))

        events = [
            event("task_started"),
            response("user", "<environment_context>private"),
            response("user", "Help"),
            item("UserMessage", "Help"),
            event("user_message", message="Help"),
            item("AgentMessage", "Answer"),
            response("assistant", "Answer", phase="final_answer"),
            response("assistant", "private", phase="analysis"),
            item("Reasoning", "private"),
            response("developer", "private"),
            response("system", "private"),
            event("task_complete"),
            event("task_started"),
            response("user", "Help"),
            response("assistant", "Reply"),
            event("task_complete"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "example.jsonl"
            path.write_text("".join(json.dumps(e) + "\n" for e in events))
            page = messages("codex", path, path.parent)
            self.assertEqual([m["text"] for m in page["messages"]], ["Help", "Answer", "Help", "Reply"])
            self.assertEqual(_read_rollout(path)[0]["request_count"], 2)
            live = Rollout()
            live.read(path)
            self.assertEqual(live.requests, 2)
            self.assertEqual(live.title, "Help")
            self.assertEqual(live.signal, "task_complete")


class FakeSocket:
    def __init__(self, state="active"):
        self.sent = []
        self.state = state

    def send(self, message):
        self.sent.append(json.loads(message))

    def recv(self, timeout):
        latest = self.sent[-1]
        result = {
            "initialize": {},
            "thread/loaded/list": {"data": ["thread"]},
            "thread/read": {"thread": {"status": {"type": self.state}}},
            "thread/turns/list": {"data": [{"id": "turn", "status": "inProgress"}]},
            "turn/steer": {"turnId": "turn"},
        }
        return json.dumps(dict(id=latest["id"], result=result[latest["method"]]))


class ControlTests(unittest.TestCase):
    def test_refuses_idle_stale_or_unloaded_threads(self):
        for state, thread, turn in [
            ("idle", "thread", "turn"),
            ("active", "other", "turn"),
            ("active", "thread", "old"),
        ]:
            socket = FakeSocket(state)
            with self.assertRaises(ValueError):
                _request(socket, thread, turn, "Stop editing")
            self.assertNotIn("turn/steer", [r["method"] for r in socket.sent])

    def test_status_never_sends_and_steer_pins_turn(self):
        socket = FakeSocket()
        self.assertEqual(_request(socket, "thread", None, ""), {"state": "active", "turn": "turn"})
        self.assertNotIn("turn/steer", [r["method"] for r in socket.sent])
        self.assertEqual(_request(socket, "thread", "turn", "Do tests"), {"state": "accepted"})
        self.assertEqual(socket.sent[-1]["params"]["expectedTurnId"], "turn")
        self.assertEqual(socket.sent[-1]["params"]["input"][0]["text"], "Do tests")
