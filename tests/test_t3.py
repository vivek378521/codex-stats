"""Local T3 linkage and turn accounting, without real user data."""

import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from codex_stats.metrics import summarize_wrapped_records
from codex_stats.models import SessionDetails, SessionRecord
from codex_stats.t3 import merge_t3


class T3Tests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, CODEX_STATS_T3_HOME=home))
        self.root = Path(home) / "userdata"
        self.root.mkdir()
        self.db = self.enterContext(closing(sqlite3.connect(self.root / "statev2.sqlite")))
        self.db.executescript("""
            CREATE TABLE orchestration_v2_projection_provider_threads(provider_thread_id, provider, payload_json);
            CREATE TABLE orchestration_v2_projection_provider_turns(
                provider_thread_id, provider_turn_id, started_at, completed_at, payload_json);
        """)
        self.sources, self.rows, self.health = [], {}, []
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def native(self, source, key):
        session = SessionRecord(
            key, self.now, self.now, "/work", "gpt-5", "openai", 33, Path("file"), None, None, source
        )
        return SessionDetails(session, 1, 30, 3, 0, None, 33, self.now)

    def turn(self, thread, native, turn, model="deepseek-v3", status="complete"):
        ref = {"driver": "codex", "nativeId": native}
        self.db.execute(
            "INSERT INTO orchestration_v2_projection_provider_threads VALUES (?, ?, ?)",
            (thread, "codex", json.dumps({"nativeThreadRef": ref})),
        )
        payload = {
            "nativeTurnRef": {"nativeId": turn},
            "model": model,
            "tokenUsage": {"usedTokens": 5000},
            "turnTokenUsage": {
                "usageScope": "main_agent",
                "usageStatus": status,
                "inputTokens": 80,
                "cachedInputTokens": 40,
                "outputTokens": 20,
            },
        }
        self.db.execute(
            "INSERT INTO orchestration_v2_projection_provider_turns VALUES (?, ?, ?, ?, ?)",
            (thread, thread + turn, self.now.isoformat(), None, json.dumps(payload)),
        )
        self.db.commit()

    def test_native_identity_wins_even_when_linked_twice(self):
        self.rows["codex"] = [self.native("codex", "same")]
        self.turn("a", "same", "turn")
        self.turn("b", "same", "turn")
        merge_t3(self.sources, self.rows, self.health)
        self.assertNotIn("t3", self.rows)
        self.assertTrue(self.rows["codex"][0].t3_linked)
        self.assertEqual(self.rows["codex"][0].effective_total_tokens(), 33)

    def test_separate_drivers_and_distinct_complete_turns(self):
        self.rows["claude"] = [self.native("claude", "same")]
        self.turn("a", "same", "one")
        self.turn("b", "same", "one")
        self.turn("b", "same", "two", "claude-opus-4")
        self.turn("b", "same", "three", status="partial")
        self.turn("c", None, "four")
        merge_t3(self.sources, self.rows, self.health)
        self.assertFalse(self.rows["claude"][0].t3_linked)
        (added,) = self.rows["t3"]
        self.assertEqual(added.effective_total_tokens(), 200)
        self.assertEqual(added.request_count, 2)
        self.assertEqual(added.cached_input_tokens, 80)
        records = summarize_wrapped_records([added], self.now)
        self.assertEqual(records["t3Linked"], 1)
        self.assertEqual({f["name"]: f["tokens"] for f in records["families"]}, {"DeepSeek": 100, "Claude": 100})

    def test_v1_matches_resume_id_and_ignores_broken_v2(self):
        with closing(sqlite3.connect(self.root / "state.sqlite")) as db:
            db.executescript("""
                CREATE TABLE provider_session_runtime(provider_name, resume_cursor_json);
                INSERT INTO provider_session_runtime VALUES ('claudeAgent','{"resume":"external","threadId":"app"}');
                INSERT INTO provider_session_runtime VALUES ('codex','{"threadId":"codex-id"}');
            """)
        self.db.execute("ALTER TABLE orchestration_v2_projection_provider_threads DROP COLUMN provider")
        self.rows["claude"] = [self.native("claude", key) for key in ("external", "app")]
        self.rows["codex"] = [self.native("codex", "codex-id")]
        merge_t3(self.sources, self.rows, self.health)
        self.assertEqual([d.t3_linked for d in self.rows["claude"]], [True, False])
        self.assertTrue(self.rows["codex"][0].t3_linked)
        self.assertIn("statev2.sqlite", self.health[0].error)
