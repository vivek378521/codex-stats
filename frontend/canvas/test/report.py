"""Exercise the normal CLI using only a temporary home and synthetic rollouts."""

import json
import os
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))

from codex_stats.cli import main

home = Path.cwd()
codex = home / ".codex"
codex.mkdir()
now = datetime.now(UTC)
with sqlite3.connect(codex / "state_5.sqlite") as db:
    db.execute("""CREATE TABLE threads (
        id TEXT PRIMARY KEY, created_at INTEGER, updated_at INTEGER,
        cwd TEXT, model TEXT, model_provider TEXT, tokens_used INTEGER,
        rollout_path TEXT, git_branch TEXT, git_origin_url TEXT)""")
    for index, name in enumerate(("parent", "child", "other")):
        path = codex / f"{name}.jsonl"
        source = {"subagent": {"thread_spawn": {"parent_thread_id": "parent"}}} if index == 1 else "cli"
        records = [
            ("session_meta", {"source": source, "id": name}),
            ("event_msg", {"type": "task_started", "turn_id": name}),
            ("event_msg", {"type": "user_message", "message": f"Codex session {name} task"}),
            ("event_msg", {"type": "user_message", "message": "PRIVATE-SYNTHETIC-PROMPT"}),
            ("event_msg", {"type": "agent_message", "message": "**Updated** *example* `code`"}),
            (
                "response_item",
                {
                    "type": "function_call",
                    "name": "exec_command",
                    "call_id": "1",
                    "arguments": '{"cmd":"echo PRIVATE-SYNTHETIC-ARGUMENT"}',
                },
            ),
        ]
        if index == 1:
            records.append(("event_msg", {"type": "task_complete", "turn_id": name}))
        path.write_text(
            "".join(
                json.dumps({"type": kind, "payload": data, "timestamp": now.isoformat()}) + "\n"
                for kind, data in records
            ),
            encoding="utf-8",
        )
        db.execute(
            "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                name,
                int(now.timestamp()) - 600,
                int(now.timestamp()),
                str(home / ("app" if index < 2 else "docs")),
                "gpt-5.4",
                "openai",
                4200,
                str(path),
                "main",
                None,
            ),
        )

# Exercise lazy decompression for the offline suite without a huge fixture.
if "--snapshot" in sys.argv:
    from codex_stats import display

    display.CANVAS_COMPRESSION_THRESHOLD = 1

with patch.dict(os.environ, {"HOME": str(home), "CODEX_STATS_DISABLE_LEADERBOARD": "1"}, clear=True):
    if "--desktop" in sys.argv:
        with patch("codex_stats.cli.launch_window") as window:
            assert main([]) == 0
            print(window.call_args.args[0])
            sys.exit(0)
    with patch("webbrowser.open", return_value=True) as browser:
        assert main(["--browser", *sys.argv[1:]]) == 0
        browser.assert_called_once()
        print(browser.call_args.args[0])
