"""Opt-in leaderboard submission.

Dashboard submissions are disabled unless ``CODEX_STATS_ENABLE_LEADERBOARD=1``
is set. The website helper opens a confirm dialog instead, so an explicit click
there is the opt-in. The browser is never trusted with a number: a page can only
send a username and totals are read from local data held by this process.

This is *not* evidence that the local totals are genuine. Local usage files and
this process are controlled by the person submitting them. The baked-in key is
therefore a deployment convenience, not a secret, and the board still needs
server-side rate limits and attestation before it can be treated as a ranking.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .models import DashboardData, DashboardWindow
from .sources import SOURCE_LABELS

PROTOCOL_VERSION = 1
ENV_ENABLE = "CODEX_STATS_ENABLE_LEADERBOARD"
ENV_BASE_URL = "CODEX_STATS_LEADERBOARD_URL"
ENV_SUBMIT_KEY = "CODEX_STATS_LEADERBOARD_KEY"
ENV_DEVICE_ID = "CODEX_STATS_DEVICE_ID"
SUBMIT_ENDPOINT = "/api/submit"
REQUEST_TIMEOUT_SECONDS = 15.0
MAX_BODY_BYTES = 4096
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
DEVICE_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")

# Defaults for deployments that have explicitly opted in. They are still public
# values: the env vars win, which lets the key rotate without a release and lets
# tests point at a local server.
#
# This is a deliberate integrity trade-off, not a secret worth protecting. Once
# this ships, the key is public, so anyone can sign a submission for their own
# device id. What stays protected: stats still come from the local database
# rather than the browser, device ids are not disclosed by the read API, and no
# one can overwrite another person's row without knowing their id. What is lost
# is the ability to stop someone claiming a larger number for themselves, or
# flooding the board with invented rows. Guarding against that has to happen
# server-side (rate limits, row caps), not here.
DEFAULT_BASE_URL = "https://codex-stats-leaderboard.vercel.app"
DEFAULT_SUBMIT_KEY = "554f68344e64f04e870de3640b7bf5a35d33903f2d084a0b679fca54a7959cf3"

# Submitting publishes a username and token totals to a third-party server, so
# it is opt-in. ``ENV_DISABLE`` remains for deployments that want a hard kill.
ENV_DISABLE = "CODEX_STATS_DISABLE_LEADERBOARD"
_TRUTHY = {"1", "true", "yes", "on"}

# How long the submit endpoint waits for a submission before stopping itself. The
# page that can submit was already handed to the browser by the time this starts,
# so the endpoint has to outlive the run that wrote it, and it has to stop on its
# own. The deadline restarts on every submission.
ENV_IDLE_TIMEOUT = "CODEX_STATS_LEADERBOARD_TIMEOUT"
DEFAULT_IDLE_TIMEOUT_SECONDS = 300.0

# ``tool_breakdown`` entries carry display labels, so map them back to source keys.
_LABEL_TO_SOURCE = {label: key for key, label in SOURCE_LABELS.items()}


class LeaderboardError(RuntimeError):
    """A submission could not be completed."""


@dataclass(frozen=True)
class LeaderboardConfig:
    base_url: str
    submit_key: bytes

    @classmethod
    def from_env(cls) -> LeaderboardConfig | None:
        if os.environ.get(ENV_ENABLE, "").strip().lower() not in _TRUTHY:
            return None
        if os.environ.get(ENV_DISABLE, "").strip().lower() in _TRUTHY:
            return None
        base_url = os.environ.get(ENV_BASE_URL, "").strip() or DEFAULT_BASE_URL
        submit_key = os.environ.get(ENV_SUBMIT_KEY, "").strip() or DEFAULT_SUBMIT_KEY
        return cls(base_url=base_url.rstrip("/"), submit_key=submit_key.encode("utf-8"))

    @classmethod
    def for_helper(cls) -> LeaderboardConfig | None:
        if os.environ.get(ENV_DISABLE, "").strip().lower() in _TRUTHY:
            return None
        base_url = os.environ.get(ENV_BASE_URL, "").strip() or DEFAULT_BASE_URL
        submit_key = os.environ.get(ENV_SUBMIT_KEY, "").strip() or DEFAULT_SUBMIT_KEY
        return cls(base_url=base_url.rstrip("/"), submit_key=submit_key.encode("utf-8"))


@dataclass(frozen=True)
class LocalStats:
    total_tokens: int
    requests: int
    sessions: int
    cost_micros: int
    clis: dict[str, int]


def _all_time_overview_window(dashboard: DashboardData) -> DashboardWindow | None:
    for scope in dashboard.scopes:
        if scope.key != "overview":
            continue
        for window in scope.windows:
            if window.key == "all":
                return window
    return None


def collect_all_time_stats(dashboard: DashboardData) -> LocalStats | None:
    """Read the all-time, all-tools totals that the dashboard already computed."""
    window = _all_time_overview_window(dashboard)
    if window is None or not window.tool_breakdown:
        return None
    clis: dict[str, int] = {}
    for entry in window.tool_breakdown:
        source_key = _LABEL_TO_SOURCE.get(entry.name, entry.name.strip().lower())
        clis[source_key] = clis.get(source_key, 0) + int(entry.total_tokens)
    summary = window.summary
    return LocalStats(
        total_tokens=int(summary.total_tokens),
        requests=int(summary.requests),
        sessions=int(summary.sessions),
        cost_micros=int(round(summary.estimated_cost_usd * 1_000_000)),
        clis={key: value for key, value in clis.items() if value > 0},
    )


def _device_id_file() -> Path:
    config_dir = Path(os.environ.get("XDG_CONFIG_HOME", "~/.config")).expanduser() / "codex-stats"
    return config_dir / "device-id"


def _read_device_id() -> str:
    try:
        value = _device_id_file().read_text(encoding="utf-8").strip().lower()
    except OSError:
        return ""
    return value if DEVICE_ID_PATTERN.match(value) else ""


def _write_device_id(value: str) -> None:
    path = _device_id_file()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value + "\n", encoding="utf-8")
        path.chmod(0o600)
    except OSError:
        return


def device_id_for(submit_key: bytes) -> str:
    """A stable, opaque per-machine id.

    The id is persisted under the config directory, so changing networks or
    network interfaces does not make the same machine look like a new device and
    split it into separate leaderboard rows. The MAC address is read locally and
    never transmitted; on first run only its HMAC is derived, and that value is
    stored. Set ``CODEX_STATS_DEVICE_ID`` to override it (32 lowercase hex).
    """
    override = os.environ.get(ENV_DEVICE_ID, "").strip().lower()
    if override:
        if not DEVICE_ID_PATTERN.match(override):
            raise ValueError(f"{ENV_DEVICE_ID} must be 32 lowercase hex characters.")
        return override
    stored = _read_device_id()
    if stored:
        return stored
    material = f"codex-stats-device:{uuid.getnode():012x}".encode("utf-8")
    value = hmac.new(submit_key, material, hashlib.sha256).hexdigest()[:32]
    _write_device_id(value)
    return value


def canonical_string(
    *,
    device_id: str,
    username: str,
    stats: LocalStats,
    ts: int,
    nonce: str,
) -> str:
    """The exact string that gets signed.

    Must stay byte-identical to ``canonicalString`` in the leaderboard app's
    ``lib/signing.js``. A pipe-delimited string is used rather than JSON so the
    two runtimes cannot disagree about key order, floats, or unicode escaping.
    """
    clis = ",".join(f"{key}:{value}" for key, value in sorted(stats.clis.items()) if value > 0)
    return "|".join(
        (
            str(PROTOCOL_VERSION),
            device_id,
            username,
            str(stats.total_tokens),
            str(stats.requests),
            str(stats.sessions),
            str(stats.cost_micros),
            clis,
            str(ts),
            nonce,
        )
    )


def build_submission_payload(
    *,
    submit_key: bytes,
    stats: LocalStats,
    username: str,
    now: float | None = None,
) -> dict[str, Any]:
    handle = username.strip()
    if not USERNAME_PATTERN.match(handle):
        raise ValueError("Username must be 1-20 characters of A-Z, a-z, 0-9, _ or -.")
    if not stats.clis:
        raise ValueError("No CLI usage found to submit.")
    ts = int(now if now is not None else time.time())
    nonce = secrets.token_hex(16)
    device_id = device_id_for(submit_key)
    message = canonical_string(
        device_id=device_id,
        username=handle,
        stats=stats,
        ts=ts,
        nonce=nonce,
    )
    return {
        "v": PROTOCOL_VERSION,
        "device_id": device_id,
        "username": handle,
        "total_tokens": stats.total_tokens,
        "requests": stats.requests,
        "sessions": stats.sessions,
        "cost_micros": stats.cost_micros,
        "clis": stats.clis,
        "ts": ts,
        "nonce": nonce,
        "signature": hmac.new(submit_key, message.encode("utf-8"), hashlib.sha256).hexdigest(),
    }


def total_page_html(stats: LocalStats, submit_path: str) -> str:
    template = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Your codex-stats total</title>
<style>
:root { color-scheme: light; font-family: ui-sans-serif, system-ui, -apple-system, sans-serif; }
body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: rgba(20, 14, 10, 0.72); }
dialog { width: min(440px, calc(100vw - 32px)); border: 1px solid rgba(72, 53, 36, 0.16); border-radius: 22px; padding: 28px; background: #fffaf2; box-shadow: 0 30px 90px rgba(0, 0, 0, 0.35); }
h1 { margin: 0 0 8px; font-size: 24px; }
.total { margin: 18px 0; font-size: 42px; font-weight: 800; font-variant-numeric: tabular-nums; }
label { display: block; margin-bottom: 8px; font-weight: 700; }
input { width: 100%; box-sizing: border-box; padding: 12px 14px; border: 1px solid rgba(72, 53, 36, 0.22); border-radius: 12px; font: inherit; }
button { margin-top: 16px; width: 100%; min-height: 46px; border: 0; border-radius: 999px; background: #0f766e; color: #fff; font: inherit; font-weight: 700; cursor: pointer; }
button:disabled { opacity: 0.6; cursor: default; }
p { margin: 10px 0 0; color: #6c6258; line-height: 1.5; }
.lede { margin: 0; }
.error { color: #b91c1c; }
.success { color: #0f766e; }
</style>
</head>
<body>
<dialog open>
<h1>Your token total</h1>
<p class="lede">Calculated locally just now. Nothing has been published yet.</p>
<div class="total">__TOTAL__</div>
<p>Estimated cost: $__COST__</p>
<form data-form>
<label for="username">Leaderboard name</label>
<input id="username" name="username" maxlength="20" pattern="[A-Za-z0-9_-]{1,20}" required autocomplete="off">
<button type="submit" data-publish>Publish to leaderboard</button>
</form>
<p data-message>Publishing shares your name, estimated cost, session and request counts, and token totals by tool. An opaque device ID identifies your entry.</p>
</dialog>
<script>
const submitPath = __SUBMIT__;
const form = document.querySelector("[data-form]");
const message = document.querySelector("[data-message]");
const button = document.querySelector("[data-publish]");
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  button.disabled = true;
  message.textContent = "Publishing…";
  message.className = "";
  try {
    const response = await fetch(submitPath, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: document.querySelector("#username").value }),
    });
    const payload = await response.json();
    if (!response.ok || !payload.ok) throw new Error(payload.error || `Request failed (${response.status})`);
    message.textContent = `Published. You are now #${payload.rank}.`;
    message.className = "success";
  } catch (error) {
    message.textContent = error.message;
    message.className = "error";
    button.disabled = false;
  }
});
</script>
</body>
</html>
"""
    return (
        template.replace("__TOTAL__", f"{stats.total_tokens:,}")
        .replace("__COST__", f"{stats.cost_micros / 1_000_000:,.2f}")
        .replace("__SUBMIT__", json.dumps(submit_path))
    )


def submit_stats(config: LeaderboardConfig, stats: LocalStats, username: str) -> dict[str, Any]:
    payload = build_submission_payload(submit_key=config.submit_key, stats=stats, username=username)
    request = urllib.request.Request(
        f"{config.base_url}{SUBMIT_ENDPOINT}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = _error_detail(error)
        raise LeaderboardError(detail or f"Leaderboard rejected the submission (HTTP {error.code}).") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise LeaderboardError(f"Could not reach the leaderboard: {error.reason if hasattr(error, 'reason') else error}") from error
    except json.JSONDecodeError as error:
        raise LeaderboardError("Leaderboard returned an unreadable response.") from error
    if not isinstance(body, dict):
        raise LeaderboardError("Leaderboard returned an unexpected response.")
    if not body.get("ok"):
        raise LeaderboardError(str(body.get("error") or "Leaderboard rejected the submission."))
    return body


def _error_detail(error: urllib.error.HTTPError) -> str:
    try:
        payload = json.loads(error.read().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, OSError):
        return ""
    if isinstance(payload, dict):
        return str(payload.get("error") or "")
    return ""


class LeaderboardSubmitServer:
    """A loopback-only endpoint that turns a username into a signed submission.

    The dashboard posts to this server. Only the username crosses that hop; the
    numbers are read from the dashboard object this server was built with, so
    editing the generated HTML cannot change what is reported. The per-run nonce
    in the path means another page in the same browser cannot drive this server.

    Binding and serving are separate steps so the submit URL can be baked into the
    HTML before anything starts listening: the dashboard is rendered once, on the
    run that creates this server, so the port has to be known at that point.
    """

    def __init__(
        self,
        config: LeaderboardConfig,
        dashboard: DashboardData | None = None,
        *,
        stats_provider: Callable[[], LocalStats | None] | None = None,
        page_html: str | None = None,
    ) -> None:
        self._config = config
        self._dashboard = dashboard
        self._stats_provider = stats_provider
        self._page_html = page_html
        self._nonce = secrets.token_hex(16)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.submit_url: str = ""
        self.port: int = 0
        self._last_submission = 0.0

    def bind(self) -> str:
        """Bind the loopback port without serving yet, and return the submit URL."""
        if self._httpd is None:
            self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _build_handler(self))
            self._httpd.daemon_threads = True
            host, port = self._httpd.server_address[:2]
            self.port = port
            self.submit_url = f"http://{str(host)}:{port}/submit/{self._nonce}"
        return self.submit_url

    @property
    def page_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    @property
    def submit_path(self) -> str:
        return f"/submit/{self._nonce}"

    def set_page_html(self, html: str) -> None:
        self._page_html = html

    def current_stats(self) -> LocalStats | None:
        if self._stats_provider is not None:
            return self._stats_provider()
        if self._dashboard is None:
            return None
        return collect_all_time_stats(self._dashboard)

    def start(self) -> str:
        """Bind, then serve in a daemon thread owned by this process."""
        url = self.bind()
        assert self._httpd is not None
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="codex-stats-leaderboard",
            daemon=True,
        )
        self._thread.start()
        return url

    def note_submission(self) -> None:
        """Record activity so the idle deadline starts again from this moment."""
        self._last_submission = time.monotonic()

    def serve_until_idle(self, timeout: float, poll_seconds: float = 1.0) -> None:
        """Serve until ``timeout`` elapses with no submission, then return.

        The endpoint has to outlive the run that wrote the dashboard, because the
        page that can submit is the page the browser already holds. But it must not
        outlive the run indefinitely, or every invocation leaves a process behind.
        The deadline therefore restarts on each submission and never exceeds
        ``timeout`` from the moment the dashboard was handed over.
        """
        if self._thread is None:
            self.start()
        self.note_submission()
        while time.monotonic() - self._last_submission < timeout:
            time.sleep(min(poll_seconds, max(timeout, 0.0)))
        self.close()

    def detach(self, timeout: float) -> bool:
        """Hand the bound port to a detached child, so this process can exit.

        Returning ``True`` means the child is serving and the caller should return
        from ``main`` immediately. ``False`` means the caller has to keep the
        process alive itself, which is the fallback where ``fork`` is unavailable.
        """
        if self._httpd is None:
            return False
        if not hasattr(os, "fork"):
            self.start()
            return False
        pid = os.fork()
        if pid == 0:
            # Child: serve until idle, then leave without running any atexit hook
            # or flushing the parent's buffered stdout a second time.
            try:
                # The child holds no output of its own, but it inherits the parent's
                # stdout. Anything reading this process's output as a stream, such as
                # a pipe into another command, would otherwise wait on the child for
                # as long as the endpoint lives. Detach the handles instead.
                devnull = os.open(os.devnull, os.O_RDWR)
                for handle in (0, 1, 2):
                    try:
                        os.dup2(devnull, handle)
                    except OSError:
                        pass
                if devnull > 2:
                    os.close(devnull)
                self.serve_until_idle(timeout)
            finally:
                os._exit(0)
        self._httpd.server_close()
        self._httpd = None
        self._thread = None
        return True

    def preview(self) -> dict[str, Any]:
        stats = self.current_stats()
        return {
            "submitUrl": self.submit_url,
            "available": stats is not None,
            "totalTokens": stats.total_tokens if stats else 0,
            "costMicros": stats.cost_micros if stats else 0,
            "requests": stats.requests if stats else 0,
            "sessions": stats.sessions if stats else 0,
            "clis": [
                {"key": key, "label": SOURCE_LABELS.get(key, key), "tokens": value}
                for key, value in sorted((stats.clis if stats else {}).items(), key=lambda item: -item[1])
            ],
        }

    

    def close(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=REQUEST_TIMEOUT_SECONDS)
            self._thread = None


def _build_handler(server: LeaderboardSubmitServer) -> type[BaseHTTPRequestHandler]:
    expected_path = f"/submit/{server._nonce}"

    class SubmitHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "codex-stats"

        def do_POST(self) -> None:  # noqa: N802 - name fixed by BaseHTTPRequestHandler
            if self.path != expected_path:
                self._respond(404, {"ok": False, "error": "Not found."})
                return
            username = self._read_username()
            if username is None:
                return
            stats = server.current_stats()
            if stats is None:
                self._respond(
                    409,
                    {"ok": False, "error": "No all-time totals are available to submit yet."},
                )
                return
            try:
                result = submit_stats(server._config, stats, username)
            except LeaderboardError as error:
                self._respond(502, {"ok": False, "error": str(error)})
                return
            except ValueError as error:
                self._respond(400, {"ok": False, "error": str(error)})
                return
            # A submission is the only reason this process stayed alive, so the idle
            # deadline restarts from here and the user gets another window to submit.
            server.note_submission()
            self._respond(200, result)

        def do_GET(self) -> None:  # noqa: N802 - name fixed by BaseHTTPRequestHandler
            if self.path == "/" and server._page_html is not None:
                self._respond_html(server._page_html)
                return
            self._respond(405, {"ok": False, "error": "Use POST."})

        def log_message(self, format: str, *args: Any) -> None:
            return

        def _read_username(self) -> str | None:
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length <= 0 or length > MAX_BODY_BYTES:
                self._respond(400, {"ok": False, "error": "Invalid request body."})
                return None
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._respond(400, {"ok": False, "error": "Invalid request body."})
                return None
            if not isinstance(body, dict):
                self._respond(400, {"ok": False, "error": "Invalid request body."})
                return None
            username = str(body.get("username") or "").strip()
            if not USERNAME_PATTERN.match(username):
                self._respond(
                    400,
                    {"ok": False, "error": "Username must be 1-20 characters of A-Z, a-z, 0-9, _ or -."},
                )
                return None
            return username

        def _respond_html(self, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _respond(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            # The dashboard is served from a file:// URL, so its origin is opaque
            # and the browser treats this as a cross-origin request. The nonce in
            # the path, not this header, is what actually gates access.
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    return SubmitHandler
