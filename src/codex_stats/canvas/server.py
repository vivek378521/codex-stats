"""A private same-origin dashboard and SSE stream, independent of leaderboard submission."""

from __future__ import annotations

import html
import json
import math
import os
import secrets
import select
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ..config import Paths
from ..dsh_ingest import dsh_sessions_dir
from ..leaderboard import LeaderboardSubmitServer
from ..sources import _claude_projects_dir, _hermes_home, _opencode_root
from . import service
from .export import export_session
from .history import History
from .inspector import database_messages, messages
from .monitor import LiveIndex, Rows
from .terminals import Terminals

IDLE_SECONDS = 60
MAX_LAYOUT = 512 * 1024

# Redeem the single-use fragment before loading any report data. The address
# bar, request logs, referrers and saved HTML never retain the credential.
_BOOTSTRAP = b"""<!doctype html><meta charset="utf-8"><title>Agenting Desk</title>
<p>Opening the local dashboard...</p><script>
const key = location.hash.slice(1);
history.replaceState(null, "", "/" + location.search);
fetch("/session", {method: "POST", body: key}).then(async r => {
  if (!r.ok) throw new Error();
  location.replace((await r.json()).path + (location.search === "?launch" ? "?launch" : ""));
}).catch(() => document.querySelector("p").textContent = "Reopen Agenting Desk to start a new dashboard.");
</script>"""


def _preferences(body: bytes) -> dict[str, str]:
    allowed = {
        "stats.view",
        "stats.mode",
        "stats.monitor",
        "stats.project",
        "stats.pinned",
        "codex-stats-theme",
        "summary-layout",
        "agent.presets",
        "workspace.teams",
        "workspace.dismissed",
        "workspace.followUp",
        "workspace.quick",
        "workspace.excluded",
        "workspace.workflows",
        "workspace.read",
        "workspace.projects",
        "workspace.last",
        "workspace.visit",
        "stats.names",
    }
    data = json.loads(body)
    if not isinstance(data, dict) or data.keys() - allowed or len(body) > MAX_LAYOUT:
        raise ValueError
    if not all(isinstance(value, str) for value in data.values()):
        raise ValueError
    return data


def _layout(body: bytes) -> dict[str, Any]:
    if len(body) > MAX_LAYOUT:
        raise ValueError
    data = json.loads(body)
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError
    allowed = {"version", "positions", "pinned", "collapsed", "viewport", "filters", "minimap", "plainAvatar"}
    if data.keys() - allowed or not isinstance(data.get("positions"), dict):
        raise ValueError
    filters = data.get("filters", {})
    if not isinstance(filters, dict) or filters.keys() - {"project", "source", "range", "status"}:
        raise ValueError
    if not all(isinstance(v, str) and len(v) <= 64 for v in filters.values()):
        raise ValueError
    for name in ("pinned", "collapsed"):
        values = data.get(name, [])
        if not isinstance(values, list) or not all(isinstance(k, str) and len(k) <= 256 for k in values):
            raise ValueError
    for name in ("minimap", "plainAvatar"):
        if name in data and not isinstance(data[name], bool):
            raise ValueError
    for key, point in [*data["positions"].items(), ("viewport", data.get("viewport"))]:
        if key == "viewport" and point is None:
            continue
        fields = {"x", "y", "zoom"} if key == "viewport" else {"x", "y"}
        if not isinstance(point, dict) or point.keys() != fields or len(key) > 256:
            raise ValueError
        if not all(isinstance(v, (int, float)) and abs(v) < 1e9 and math.isfinite(v) for v in point.values()):
            raise ValueError
    return data


def _json(data: object) -> bytes:
    return json.dumps(data, separators=(",", ":"), allow_nan=False).encode()


class CanvasServer(ThreadingHTTPServer):
    def __init__(self, paths: Paths, page: str, *, canvas_first: bool = False, background_report: bool = False) -> None:
        self.paths = paths
        self.submit: LeaderboardSubmitServer | None = None
        self.refresh_lock = threading.Lock()
        self.export_lock = threading.Lock()
        self.history = History()
        self.index = LiveIndex(paths)
        self.terminals = Terminals(self.index)
        self.control_slots = threading.BoundedSemaphore(4)
        self.preferences = paths.dashboard_file.with_name("preferences.json")
        self.layout = paths.dashboard_file.with_name("canvas-layout.json")
        self.prefix = f"/dashboard-{secrets.token_hex(8)}/"
        self.keys: dict[bytes, float] = {}
        self.cookie = f"canvas={secrets.token_urlsafe(32)}"
        self.loading_report = background_report
        self.page = page
        if canvas_first:
            self.page = page.replace(
                'data-default-view="summary" data-view="summary"', 'data-default-view="canvas" data-view="canvas"'
            )
        self.page = self.page.replace("data-canvas-mount></div>", "data-canvas-mount data-live></div>", 1)
        self.last_seen = time.monotonic()
        self.streams = threading.BoundedSemaphore(8)
        super().__init__(("127.0.0.1", 0), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.terminals.endpoint = self.origin + "/comms-mcp"
        self.launch_key = self.issue_key()
        self.url = self.origin + "/#" + self.launch_key.decode()

    def issue_key(self) -> bytes:
        with self.index.condition:
            self.last_seen = time.monotonic()
            self.keys = {key: expires for key, expires in self.keys.items() if expires > self.last_seen}
            if len(self.keys) >= 32:
                self.keys.pop(next(iter(self.keys)))
            key = secrets.token_urlsafe(32).encode()
            self.keys[key] = self.last_seen + 60
            return key

    def run(self, idle: float = IDLE_SECONDS, listener: socket.socket | None = None) -> None:
        self.timeout = min(1, idle)
        self.index.start()
        try:
            while time.monotonic() - self.last_seen < idle or self.terminals.running():
                if listener is None:
                    self.handle_request()
                    continue
                ready, _, _ = select.select([self.socket, listener], [], [], self.timeout)
                if listener in ready:
                    with listener.accept()[0] as client:
                        try:
                            client.sendall(self.origin.encode() + b"/#" + self.issue_key() + b"\n")
                        except OSError:
                            pass
                if self.socket in ready:
                    self.handle_request()
        finally:
            self.history.clear()
            self.terminals.close()
            self.index.stop.set()
            with self.index.condition:
                self.index.condition.notify_all()
            self.server_close()
            if self.submit:
                self.submit.close()

    def dashboard(self) -> bytes:
        page = self.page
        for file, validate, name in (
            (self.layout, _layout, "layout"),
            (self.preferences, _preferences, "preferences"),
        ):
            try:
                attr = html.escape(_json(validate(file.read_bytes())).decode(), quote=True)
            except (OSError, ValueError, RecursionError):
                continue
            page = page.replace("data-canvas-mount data-live", f'data-canvas-mount data-live data-{name}="{attr}"', 1)
        return page.encode()


class Handler(BaseHTTPRequestHandler):
    server: CanvasServer

    def log_message(self, format: str, *args: Any) -> None:
        pass  # Do not log private paths, session IDs or credentials.

    def _local(self, *, writing: bool = False) -> bool:
        origin = self.headers.get("Origin")
        return (
            self.headers.get("Host") == self.server.origin.removeprefix("http://")
            and (origin == self.server.origin or (not writing and origin is None))
            and self.headers.get("Sec-Fetch-Site") in (None, "none", "same-origin")
        )

    def _allowed(self, *, writing: bool = False) -> bool:
        return (
            self._local(writing=writing)
            and self.path.startswith(self.server.prefix)
            and self.server.cookie in self.headers.get("Cookie", "").split("; ")
        )

    def _control(self, body: dict[str, Any]) -> dict[str, Any]:
        from .codex_control import control

        key = body["id"]
        with self.server.index.condition:
            if key not in self.server.index.rows.get("codex", {}):
                raise ValueError("Session unavailable.")
        if not self.server.control_slots.acquire(blocking=False):
            raise ValueError("Codex is busy. Try again.")
        try:
            thread = key.removeprefix("codex:")
            home = self.server.index.paths.codex_home
            if body["action"] == "status":
                return control(home, thread)
            if (
                body["action"] != "steer"
                or not isinstance(body.get("turn"), str)
                or not isinstance(body.get("text"), str)
            ):
                raise ValueError
            return control(home, thread, body["turn"], body["text"])
        finally:
            self.server.control_slots.release()

    def _export(self, body: dict[str, Any]) -> dict[str, Any]:
        key, raw = body["id"], body["raw"]
        if not isinstance(key, str) or not isinstance(raw, bool):
            raise ValueError
        source = key.partition(":")[0]
        index = self.server.index
        with index.condition:
            row = index.rows[source][key]
            detail = index.details[source][key]
        root = {
            "codex": index.paths.codex_home,
            "claude": _claude_projects_dir(),
            "dsh": dsh_sessions_dir(),
            "opencode": _opencode_root(),
            "hermes": _hermes_home(),
        }[source]
        if not self.server.export_lock.acquire(blocking=False):
            return {"error": "Another export is in progress. Try again shortly."}
        try:
            return {"folder": str(export_session(row, detail, root, raw=raw))}
        finally:
            self.server.export_lock.release()

    def do_POST(self) -> None:
        route = self.path.removeprefix(self.server.prefix)
        if self.path == "/comms-mcp":
            auth = self.headers.get("Authorization", "")
            if not self._local() or not auth.startswith("Bearer "):
                self.send_error(403)
                return
            try:
                self.connection.settimeout(5)
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= MAX_LAYOUT:
                    raise ValueError
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError
                with self.server.terminals.lock:
                    reply = self.server.terminals.rooms.rpc(auth[7:], body)
            except PermissionError:
                self.send_error(403)
                return
            except (KeyError, TypeError, ValueError, RecursionError):
                self.send_error(400)
                return
            if "id" in body:
                self._send(_json(reply))
            else:
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
            return
        if route in ("terminal", "codex-control", "export-session"):
            if not self._allowed(writing=True) or self.headers.get("X-Canvas") != route:
                self.send_error(403)
                return
            try:
                self.connection.settimeout(5)
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= (8 * 1024 * 1024 if route == "terminal" else MAX_LAYOUT):
                    raise ValueError
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict) or (size > MAX_LAYOUT and body.get("action") != "attachment"):
                    raise ValueError
                self.server.last_seen = time.monotonic()
                if route == "export-session":
                    result = self._export(body)
                elif route == "codex-control":
                    result = self._control(body)
                else:
                    if body.get("action") == "history-search":
                        result = self.server.history.search(self.server.index, body)
                    elif body.get("action") == "history-clear":
                        result = self.server.history.clear()
                    else:
                        result = self.server.terminals.request(body)
            except (KeyError, TypeError, ValueError, OSError, RuntimeError, OverflowError, sqlite3.Error) as exc:
                message = str(exc) if type(exc) is ValueError and str(exc) else "Terminal request failed."
                if route == "export-session":
                    message = "Could not export. Check the session source and Downloads folder permissions."
                result = {"error": message}
            self._send(_json(result))
            return
        if self.path == self.server.prefix + "refresh":
            if not self._allowed(writing=True) or self.headers.get("X-Canvas") != "refresh":
                self.send_error(403)
                return
            if not self.server.refresh_lock.acquire(blocking=False):
                self.send_error(409)
                return
            try:
                from ..cli import _build_dashboard, _leaderboard_preview, _start_leaderboard, _write_dashboard_output
                from ..display import format_dashboard_html

                initial = self.server.loading_report
                if self.headers.get("X-Initial-Report") and not initial:
                    self._send(b"{}")
                    return
                dashboard = _build_dashboard(self.server.paths)
                submit = (
                    _start_leaderboard(dashboard)
                    if initial or 'data-action="submit-leaderboard"' in self.server.page
                    else None
                )
                if submit:
                    submit.start()
                try:
                    page = format_dashboard_html(dashboard, leaderboard=_leaderboard_preview(submit))
                    if initial:
                        _write_dashboard_output(page, self.server.paths.dashboard_file)
                except Exception:
                    if submit:
                        submit.close()
                    raise
                old, self.server.submit = self.server.submit, submit
                if old:
                    old.close()
                self.server.loading_report = False
                self.server.page = page.replace("data-canvas-mount></div>", "data-canvas-mount data-live></div>", 1)
            except Exception:
                self.send_error(500)
                return
            finally:
                self.server.refresh_lock.release()
            self._send(b"{}")
            return
        if not self._local(writing=True) or self.path != "/session" or self.headers.get("Content-Length") != "43":
            self.send_error(403)
            return
        self.connection.settimeout(3)
        key = self.rfile.read(43)
        with self.server.index.condition:
            if self.server.keys.pop(key, 0) <= time.monotonic():
                self.send_error(403)
                return
        body = _json({"path": self.server.prefix})
        self.send_response(200)
        self.send_header("Set-Cookie", f"{self.server.cookie}; Path={self.server.prefix}; HttpOnly; SameSite=Strict")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _headers(self, mime: str, size: int | None = None) -> None:
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Type", mime)
        if size is not None:
            self.send_header("Content-Length", str(size))
        self.end_headers()

    def _send(self, body: bytes, mime: str = "application/json") -> None:
        self._headers(mime, len(body))
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/comms-mcp":
            self.send_error(405)
            return
        if self.path in ("/", "/?launch") and self._local():
            self._send(_BOOTSTRAP, "text/html; charset=utf-8")
            return
        if not self._allowed():
            self.send_error(404)
            return
        route = urlsplit(self.path[len(self.server.prefix) :])
        self.server.last_seen = time.monotonic()
        if not route.path:
            self._send(self.server.dashboard(), "text/html; charset=utf-8")
        elif route.path == "events":
            self._stream()
        elif route.path == "messages":
            params = parse_qs(route.query)
            try:
                key = params["id"][0]
                source = key.partition(":")[0]
                with self.server.index.condition:
                    path = self.server.index.details[source][key].session.rollout_path
                before = int(params["before"][0]) if "before" in params else None
                if source in ("opencode", "hermes"):
                    self._send(_json(database_messages(source, path, key.partition(":")[2], before)))
                    return
                root = {
                    "codex": self.server.index.paths.codex_home,
                    "claude": _claude_projects_dir(),
                    "dsh": dsh_sessions_dir(),
                }[source]
                self._send(_json(messages(source, path, root, before)))
            except (KeyError, OSError, ValueError):
                self.send_error(404)
        else:
            self.send_error(404)

    def do_PUT(self) -> None:
        route = self.path.removeprefix(self.server.prefix)
        if not self._allowed(writing=True) or route not in ("layout", "preferences"):
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_LAYOUT or self.headers.get("X-Canvas") != route:
                raise ValueError
            self.connection.settimeout(5)
            validate = _preferences if route == "preferences" else _layout
            body = _json(validate(self.rfile.read(size)))
            target = self.server.preferences if route == "preferences" else self.server.layout
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                stream.write(body)
            try:
                os.replace(stream.name, target)
            finally:
                Path(stream.name).unlink(missing_ok=True)
            self._send(b"{}")
        except (ValueError, OSError, RecursionError):
            self.send_error(400)

    def _stream(self) -> None:
        if not self.server.streams.acquire(blocking=False):
            self.send_error(503)
            return
        try:
            self.connection.settimeout(5)
            self._headers("text/event-stream")
            index = self.server.index
            previous: dict[str, Rows] = {}
            version = -1
            while not index.stop.is_set():
                self.server.last_seen = time.monotonic()
                version, previous, patch = index.changes(previous, version)
                if patch:
                    self.wfile.write(f"id: {version}\ndata: ".encode() + _json(patch) + b"\n\n")
                else:
                    self.wfile.write(b": keepalive\n\n")
                self.wfile.flush()
        except OSError:
            pass
        finally:
            self.server.streams.release()


def launch(paths: Paths, *, canvas_first: bool, background_report: bool = False) -> str | None:
    """Concurrent launches share a single local terminal registry."""
    with service.startup(paths):
        return service.reconnect(paths) or _spawn(paths, canvas_first, background_report)


def _spawn(paths: Paths, canvas_first: bool, background_report: bool) -> str | None:
    with tempfile.TemporaryDirectory(prefix="codex-stats-") as tmp:
        ready = Path(tmp) / "ready"
        env = os.environ.copy()
        args = [sys.executable]
        if getattr(sys, "frozen", False):
            args.append("--canvas-worker")
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        else:
            args.extend(["-P", "-m", f"{__package__}.server"])
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
        env["CODEX_STATS_BACKGROUND_REPORT"] = "1" if background_report else "0"
        env["CODEX_STATS_READY"] = str(ready)
        env["CODEX_STATS_CANVAS_FIRST"] = "1" if canvas_first else "0"
        env["XDG_CACHE_HOME"] = str(paths.dashboard_file.parent.parent)
        process = subprocess.Popen(
            args,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        deadline = time.monotonic() + 8
        while process.poll() is None and time.monotonic() < deadline:
            if ready.exists():
                return ready.read_text(encoding="ascii")
            time.sleep(0.025)
        if process.poll() is None:
            process.terminate()
        return None


def worker() -> int:
    paths = Paths.discover()
    ready = Path(os.environ.pop("CODEX_STATS_READY"))
    background = os.environ.pop("CODEX_STATS_BACKGROUND_REPORT", "0") == "1"
    if background:
        from ..cli import _workspace_shell

        page = _workspace_shell()
    else:
        page = paths.dashboard_file.read_text(encoding="utf-8")
    server = CanvasServer(
        paths, page, canvas_first=os.environ.pop("CODEX_STATS_CANVAS_FIRST") == "1", background_report=background
    )
    with service.listener(paths) as sock:
        pending = ready.with_suffix(".tmp")
        pending.write_text(server.url, encoding="ascii")
        pending.replace(ready)
        server.run(listener=sock)
    return 0


if __name__ == "__main__":
    raise SystemExit(worker())
