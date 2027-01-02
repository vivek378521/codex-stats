"""Local Canvas-owned interactive harnesses. Never persist terminal traffic."""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import threading
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

from . import local_tools, tasks, teams
from .comms import Rooms, launch_config
from .monitor import LiveIndex

HARNESS = {
    "codex": "Codex",
    "claude": "Claude Code",
    "opencode": "OpenCode",
    "hermes": "Hermes",
    "dsh": "DeepSeek Harness",
}
LIMIT = 1024 * 1024


def executable(name: str) -> str | None:
    if os.name != "posix" or name not in HARNESS:
        return None
    path = os.environ.get("PATH", os.defpath).split(os.pathsep)
    path.extend(str(Path.home() / p) for p in (".local/bin", ".opencode/bin", ".bun/bin"))
    path.extend(["/opt/homebrew/bin", "/usr/local/bin"])
    return shutil.which(name, path=os.pathsep.join(p for p in path if os.path.isabs(p)))


def auth(name: str, binary: str) -> str:
    if name not in ("codex", "claude"):
        return "Sign-in handled by harness"
    try:
        args = ["login", "status"] if name == "codex" else ["auth", "status", "--json"]
        check = subprocess.run(
            [binary, *args], capture_output=True, stdin=subprocess.DEVNULL, cwd=Path.home(), timeout=4
        )
        if name == "claude":
            return "Signed in" if json.loads(check.stdout)["loggedIn"] else "Sign in on launch"
        if check.returncode == 0:
            return "Signed in"
        if b"Not logged in" in check.stdout + check.stderr:
            return "Sign in on launch"
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        pass
    return "Status unknown"


class Terminal:
    def __init__(self, name: str, directory: str, model: str, resume: str = "", endpoint: str = "", brief: str = ""):
        import termios

        binary = executable(name)
        cwd = Path(directory).expanduser()
        if not binary or not cwd.is_absolute() or not cwd.is_dir():
            raise ValueError("Choose an installed harness and an existing absolute project directory.")
        if model and (name == "dsh" or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:@+-]{0,199}", model)):
            raise ValueError("Check the model ID or leave it blank for the harness default.")
        args = [binary, "headless"] if name == "dsh" else [binary]
        self.token = secrets.token_urlsafe(32) if endpoint else ""
        self.connected = False
        if model:
            args.extend(["--model", model])
        env = {**os.environ, "TERM": "xterm-256color", "COLORTERM": "truecolor"}
        self.comms_dir = None
        if endpoint:
            env["CANVAS_COMMS_TOKEN"] = self.token
            if name in ("hermes", "dsh"):
                self.comms_dir = tempfile.TemporaryDirectory(prefix="canvas-comms-")
            args.extend(launch_config(name, endpoint, env, Path(self.comms_dir.name) if self.comms_dir else None))
        self.info = dict(
            id=secrets.token_hex(12),
            name=name,
            directory=str(cwd),
            model=model,
            project=sha256(str(cwd.resolve()).encode("utf-8", "surrogatepass")).hexdigest()[:24],
            started=datetime.now(UTC).isoformat(),
            label=HARNESS[name],
        )
        self.existing: set[str] = set()
        self.session: str | None = None
        if resume:
            args.extend(
                [{"codex": "resume", "opencode": "--session", "dsh": "--session-id"}.get(name, "--resume"), resume]
            )
            self.session = f"{name}:{resume}"
        elif name == "claude":
            session_id = str(uuid4())
            args.extend(["--session-id", session_id])
            self.session = f"claude:{session_id}"
        if brief:
            if name in ("codex", "claude"):
                args.extend(["--", brief])
            elif name == "opencode":
                args.extend(["--prompt", brief])
            else:
                raise ValueError("Choose Codex, Claude Code or OpenCode to start a task.")
        if name == "dsh":
            args.append("-")
        self.lock = threading.Lock()
        self.last_output = self.info["started"]
        self.output = bytearray()
        self.offset = 0
        self.rows, self.cols = 28, 90
        master, slave = os.openpty()
        self.master = master
        try:
            termios.tcsetwinsize(slave, (self.rows, self.cols))
            if name == "dsh":
                os.write(slave, b"DeepSeek Harness: type one task, press Enter, then Ctrl+D to submit.\n")
            # Reopen the slave after setsid to acquire a controlling terminal.
            # Only the fixed script is parsed. User values are positional arguments.
            self.process = subprocess.Popen(
                ["/bin/sh", "-c", 'tty=$1; shift; exec "$@" <"$tty" >"$tty" 2>&1', "canvas", os.ttyname(slave), *args],
                cwd=cwd,
                start_new_session=True,
                stdin=slave,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
            )
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)
        threading.Thread(target=self.read, daemon=True).start()

    def read(self) -> None:
        try:
            while chunk := os.read(self.master, 32768):
                with self.lock:
                    self.last_output = datetime.now(UTC).isoformat()
                    self.output.extend(chunk)
                    self.offset += len(chunk)
                    del self.output[:-LIMIT]
        except OSError:
            pass  # Linux returns EIO when the slave closes.
        finally:
            with self.lock:
                os.close(self.master)
                self.master = -1
            self.process.wait()
            if self.comms_dir:
                self.comms_dir.cleanup()

    def snapshot(self, cursor: int) -> dict[str, Any]:
        with self.lock:
            start = max(0, self.offset - len(self.output))
            data = self.output[max(0, cursor - start) :]
            return dict(
                **self.info,
                session=self.session,
                exit=self.process.poll(),
                rows=self.rows,
                cols=self.cols,
                cursor=self.offset,
                last_output=self.last_output,
                data=base64.b64encode(data).decode("ascii"),
            )

    def send(self, data: str, rows: int, cols: int, expected: int | None = None) -> None:
        import termios

        with self.lock:
            if self.master < 0 or self.process.poll() is not None:
                raise ValueError("Terminal has exited.")
            if expected is not None:
                if self.offset != expected or getattr(self, "submitted", None) == expected:
                    raise ValueError("Terminal changed. Open it to check the prompt before sending.")
                self.submitted = expected
            if rows and cols:
                self.rows, self.cols = min(500, max(2, rows)), min(600, max(10, cols))
                termios.tcsetwinsize(self.master, (self.rows, self.cols))
            fd = os.dup(self.master)
        try:
            pending = data.encode()
            while pending:
                pending = pending[os.write(fd, pending) :]
        finally:
            os.close(fd)

    def stop(self) -> None:
        if self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGHUP)
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait()
            except ProcessLookupError:
                pass


class Terminals:
    def __init__(self, index: LiveIndex) -> None:
        self.index = index
        self.rooms = Rooms(self)
        self.endpoint = ""
        self.version = -1
        self.lock = threading.Lock()
        self.items: dict[str, Terminal] = {}
        teams.restore(self)

    def spawn_task(self, task, agent, model, brief, room):
        with self.index.condition:
            baseline = self.index.rows.get(agent, {})
        terminal = Terminal(agent, task["directory"], model, "", endpoint=self.endpoint, brief=brief)
        terminal.info["task"] = task["id"]
        if not terminal.session:
            terminal.existing = {key for key, row in baseline.items() if row["project_key"] == terminal.info["project"]}
        self.version = -1
        self.items[terminal.info["id"]] = terminal
        if room:
            self.rooms.move("terminal:" + terminal.info["id"], room)
        return terminal

    def remember_room(self, room):
        if room.get("task"):
            with tasks.database(self.task_path) as db:
                teams.persist(db, room)

    @property
    def task_path(self) -> Path:
        return self.index.paths.dashboard_file.with_name("tasks.sqlite3")

    def link_sessions(self) -> None:
        # Match only newly recorded top-level sessions. Keep links stable across
        # browser refreshes and never assign the same history to two terminals.
        with self.index.condition:
            if self.index.version == self.version:
                return
            self.version = self.index.version
            rows = self.index.rows.copy()
        claimed = {t.session for t in self.items.values() if t.session}
        for terminal in reversed(self.items.values()):
            if terminal.session or terminal.process.poll() is not None:
                continue
            info = terminal.info
            started = datetime.fromisoformat(info["started"]).replace(microsecond=0)
            candidates = [
                row["id"]
                for row in rows.get(info["name"], {}).values()
                if row["project_key"] == info["project"]
                and not row["is_subagent"]
                and (not info.get("marker") or row.get("title", "").startswith(info["marker"]))
                and row["id"] not in terminal.existing
                and row["id"] not in claimed
                and row["created_at"]
                and datetime.fromisoformat(row["created_at"]) >= started
            ]
            if len(candidates) == 1:
                if terminal.info.get("task"):
                    with tasks.database(self.task_path) as db:
                        db.execute("UPDATE tasks SET session=? WHERE terminal=?", (candidates[0], info["id"]))
                        row = db.execute("SELECT data FROM teams WHERE id=?", (info["task"],)).fetchone()
                        if row:
                            team = json.loads(row[0])
                            for member in team["slots"]:
                                if member["terminal"] == info["id"]:
                                    member["session"] = candidates[0]
                            teams.save(db, info["task"], team)
                terminal.session = candidates[0]
                terminal.existing.clear()
                claimed.add(terminal.session)

    def running(self) -> bool:
        with self.lock:
            return any(t.process.poll() is None for t in self.items.values())

    def close(self) -> None:
        with self.lock:
            for t in self.items.values():
                t.stop()
            self.items.clear()

    def request(self, body: dict[str, Any]) -> Any:
        action = body["action"]
        if action == "overlaps":
            return local_tools.overlaps(self.index)
        if action == "conflicts":
            return local_tools.conflicts(self, body["directory"])
        if action == "open-project":
            return local_tools.open_project(body["directory"], body["editor"], body.get("file", ""))
        if action == "attachment":
            return local_tools.attachment(self.task_path.parent, body)
        if action == "session-context":
            source = body["session"].partition(":")[0]
            with self.index.condition:
                detail = self.index.details[source][body["session"]]
            return dict(
                directory=detail.session.cwd,
                branch=detail.session.git_branch,
                files=list(
                    dict.fromkeys(os.path.relpath(p, detail.session.cwd) for p in local_tools.edit_paths(detail))
                )[:40],
                latest=[
                    dict(name=c.name, verb=c.verb, file=c.file_path, status=c.status) for c in detail.tool_calls[-5:]
                ],
                checks=[[t.verb or t.name, t.status] for t in detail.tool_calls if t.is_verification][-6:],
                errors=[c.name for c in detail.tool_calls if c.is_error][-10:],
            )
        if action == "task-delete":
            with self.lock:
                result = tasks.request(self.task_path, body)
                for key, room in list(self.rooms.rooms.items()):
                    if room.get("task") == body["id"]:
                        del self.rooms.rooms[key]
                return result
        if action in ("tasks", "task-save", "task-done", "task-changes"):
            return tasks.request(self.task_path, body)
        if action == "session-changes":
            key = body["id"]
            with self.index.condition:
                directory = self.index.directories[key.partition(":")[0]][key]
            if not directory or not os.path.isabs(directory):
                raise ValueError("No local checkout for this session.")
            return dict(directory=directory, **tasks.changes(directory))
        if action == "quick-options":
            with self.index.condition:
                directories = [
                    d for rows in self.index.directories.values() for d in rows.values() if d and os.path.isabs(d)
                ]
            cwd = str(Path.cwd())
            return dict(
                directory=cwd,
                projects=list(dict.fromkeys([cwd, *directories]))[:100],
                tools=[dict(name=k, label=HARNESS[k]) for k in teams.SUPPORTED if executable(k)],
            )
        if action == "folders":
            folder = Path(body["directory"]).expanduser()
            if not folder.is_absolute() or not folder.is_dir():
                raise ValueError("Enter an existing absolute directory to browse.")
            return dict(
                directory=str(folder),
                parent=str(folder.parent),
                folders=sorted(p.name for p in folder.iterdir() if not p.name.startswith(".") and p.is_dir()),
            )
        session = body.get("session")
        directory = str(Path.home())
        resume = ""
        if session and action in ("options", "start"):
            source, _, identifier = session.partition(":")
            with self.index.condition:
                row = self.index.rows[source][session]
                directory = self.index.directories[source][session]
            if body.get("resume"):
                if (
                    source not in HARNESS
                    or row["is_subagent"]
                    or row["status"]["state"] in ("working", "waiting", "repeating")
                    or not re.fullmatch(
                        {
                            "opencode": r"ses_[a-zA-Z0-9_-]{1,120}",
                            "hermes": r"[a-zA-Z0-9][a-zA-Z0-9_-]{1,120}",
                            "dsh": r"[a-zA-Z0-9][a-zA-Z0-9_-]{1,120}",
                        }.get(source, r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"),
                        identifier,
                    )
                    or (action == "start" and (body["name"] != source or body["directory"] != directory))
                ):
                    raise ValueError("This session cannot be resumed here.")
                resume = identifier
        if action == "options":
            return dict(
                directory=directory,
                tools=[
                    dict(name=k, label=v, installed=bool(binary), status=auth(k, binary) if binary else "Unavailable")
                    for k, v in HARNESS.items()
                    for binary in [executable(k)]
                ],
            )
        with self.lock:
            if action in ("task-add", "task-room", "task-handoff", "task-retry"):
                return teams.update(self, body)
            if action == "comms":
                old = self.rooms.rooms.get(body.get("room"))
                result = self.rooms.request(body)
                if body["op"] == "delete" and old and old.get("task"):
                    with tasks.database(self.task_path) as db:
                        db.execute("DELETE FROM task_rooms WHERE id=?", (old["task"],))
                elif body["op"] in ("move", "create"):
                    for room in self.rooms.rooms.values():
                        if room.get("task"):
                            self.remember_room(room)
                elif old and body["op"] != "list":
                    self.remember_room(old)
                return result
            if action == "start":
                if len(self.items) >= 12:
                    raise ValueError("Close a terminal before opening another.")
                with self.index.condition:
                    baseline = self.index.rows.get(body["name"], {})
                if resume and any(t.session == session for t in self.items.values()):
                    raise ValueError("Open or close the existing terminal first.")
                room = body.get("room", "")
                if room and room not in self.rooms.rooms:
                    raise ValueError("Room no longer available.")
                args = (body["name"], body["directory"], body["model"], resume)
                if body.get("task"):
                    return teams.start(self, body)
                elif self.endpoint:
                    terminal = Terminal(*args, endpoint=self.endpoint)
                else:
                    terminal = Terminal(*args)
                if room:
                    if resume:
                        self.rooms.move(session, "")
                    self.rooms.move("terminal:" + terminal.info["id"], room)
                if not terminal.session:
                    terminal.existing = {
                        key for key, row in baseline.items() if row["project_key"] == terminal.info["project"]
                    }
                self.version = -1
                self.items[terminal.info["id"]] = terminal
                return terminal.info
            if action == "poll":
                cursors = body["cursors"]
                if not isinstance(cursors, dict):
                    raise ValueError
                if self.items:
                    self.link_sessions()
                return [t.snapshot(int(cursors.get(k, 0))) for k, t in self.items.items()]
            terminal = self.items[body["id"]]
            if action == "end":
                terminal.stop()
                mid = "terminal:" + body["id"]
                for room in self.rooms.rooms.values():
                    if mid in room["members"]:
                        self.rooms.move(mid, "")
                        if terminal.session:
                            self.rooms.move(terminal.session, room["id"])
                del self.items[body["id"]]
                return {}
        if action == "follow-up":
            text, cursor = body["text"], body["cursor"]
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 4000
                or not text.isprintable()
                or type(cursor) is not int
                or cursor <= 0
                or terminal.info["name"] not in teams.SUPPORTED
            ):
                raise ValueError("Use the terminal to send this instruction.")
            terminal.send(text + "\r", 0, 0, cursor)
            return {}
        if action != "input" or not isinstance(body.get("data"), str):
            raise ValueError
        terminal.send(body["data"], int(body.get("rows", 0)), int(body.get("cols", 0)))
        return {}
