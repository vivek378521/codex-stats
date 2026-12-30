"""Local workspace tasks. No terminal output or diffs are stored here."""

from __future__ import annotations

import json
import secrets
import sqlite3
import subprocess
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryFile
from typing import Any, Iterator


@contextmanager
def database(path: Path) -> Iterator[sqlite3.Connection]:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.touch(mode=0o600)
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY, brief TEXT NOT NULL, terminal TEXT UNIQUE,
                session TEXT, directory TEXT, agent TEXT, done INTEGER DEFAULT 0
            )""")
            for table in ("teams", "task_rooms"):
                db.execute(f"CREATE TABLE IF NOT EXISTS {table} (id TEXT PRIMARY KEY, data TEXT NOT NULL)")
            yield db
    except sqlite3.Error as exc:
        raise ValueError("Cannot access the local task database.") from exc


def start_commit(directory: str) -> str:
    """Keep a baseline only for clean shared checkouts. Never stage files."""

    def git(*args):
        return subprocess.run(
            ["git", "-c", "core.fsmonitor=false", *args],
            cwd=Path(directory).expanduser(),
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            check=True,
            timeout=3,
        ).stdout

    try:
        commit = git("rev-parse", "--verify", "HEAD").decode().strip()
        return "" if git("status", "--porcelain", "--untracked-files=normal") else commit
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""


def changes(directory: str, base: str = "HEAD") -> dict[str, str]:
    def git(*args: str) -> str:
        with TemporaryFile() as output:
            try:
                result = subprocess.run(
                    ["git", "--no-pager", "-c", "core.fsmonitor=false", *args],
                    cwd=directory,
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ValueError("Git review unavailable. Check the project directory and Git installation.") from exc
            if result.returncode:
                raise ValueError("Cannot read changes. Check that this is a Git checkout with a commit.")
            output.seek(0)
            data = output.read(200001)
            return data[:200000].decode(errors="replace") + ("\n… preview truncated" if len(data) > 200000 else "")

    return dict(
        status=git("status", "--short"), diff=git("diff", "--no-ext-diff", "--no-textconv", "--no-color", base, "--")
    )


def request(path: Path, body: dict[str, Any]) -> Any:
    action = body["action"]
    with database(path) as db:
        if action == "tasks":
            teams = {r["id"]: json.loads(r["data"]) for r in db.execute("SELECT * FROM teams")}
            return [
                dict(row, team=teams.get(row["id"])) for row in db.execute("SELECT * FROM tasks ORDER BY rowid DESC")
            ]
        if action == "task-save":
            brief = body["brief"]
            if not isinstance(brief, str) or not brief.strip() or len(brief) > 8000 or "\0" in brief:
                raise ValueError("Enter a task of up to 8,000 characters.")
            key = body.get("id") or secrets.token_hex(12)
            if body.get("id"):
                cursor = db.execute(
                    "UPDATE tasks SET brief=? WHERE id=? AND terminal IS NULL", (brief.strip(), body["id"])
                )
                if not cursor.rowcount:
                    raise ValueError("This task is no longer in the backlog.")
            else:
                db.execute("INSERT INTO tasks(id,brief) VALUES (?,?)", (key, brief.strip()))
            return {"id": key}
        key = body["id"]
        if action == "task-delete":
            if not db.execute("DELETE FROM tasks WHERE id=? AND (terminal IS NULL OR done=1)", (key,)).rowcount:
                raise ValueError("Only backlog or finished tasks can be deleted.")
            db.execute("DELETE FROM teams WHERE id=?", (key,))
            db.execute("DELETE FROM task_rooms WHERE id=?", (key,))
            return {}
        if action == "task-done":
            db.execute("UPDATE tasks SET done=? WHERE id=? AND terminal IS NOT NULL", (int(body["done"] is True), key))
            return {}
        if action == "task-changes":
            row = db.execute("SELECT directory FROM tasks WHERE id=?", (key,)).fetchone()
            if row and row[0]:
                team = db.execute("SELECT data FROM teams WHERE id=?", (key,)).fetchone()
                config = json.loads(team[0]) if team else {}
                return changes(row[0], config.get("base") or config.get("start_commit") or "HEAD")
        raise ValueError("Task unavailable.")
