"""Detached workspace window for the CLI and packaged desktop entry point."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit


def launch_window(target: str | Path) -> None:
    """Return the terminal to the user once the dashboard has actually loaded."""
    with tempfile.TemporaryDirectory(prefix="codex-stats-window-") as tmp:
        ready = Path(tmp) / "ready"
        env = os.environ.copy()
        env["CODEX_STATS_WINDOW_READY"] = str(ready)
        args = [sys.executable]
        # Windows GUI executables have no Python stdin, even with a redirected pipe.
        use_env = sys.platform == "win32" and getattr(sys, "frozen", False)
        env.pop("CODEX_STATS_WINDOW_TARGET", None)
        if use_env:
            env["CODEX_STATS_WINDOW_TARGET"] = str(target)
        if getattr(sys, "frozen", False):
            args.append("--workspace-window")
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        else:
            args.extend(["-P", "-m", f"{__package__}.desktop"])
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
        # Keep the single-use launch credential out of argv and disk logs.
        process = subprocess.Popen(
            args,
            env=env,
            stdin=subprocess.DEVNULL if use_env else subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        if process.stdin is not None:
            with process.stdin:
                process.stdin.write(str(target).encode("utf-8"))
        deadline = time.monotonic() + 30
        while process.poll() is None and time.monotonic() < deadline:
            if ready.exists():
                return
            time.sleep(0.05)
        if ready.exists():
            return
        if process.poll() is None:
            process.terminate()
        raise OSError("The desktop window did not load. Check that a graphical session and webview are available.")


def worker() -> int:
    ready = Path(os.environ.pop("CODEX_STATS_WINDOW_READY"))
    target = os.environ.pop("CODEX_STATS_WINDOW_TARGET", None) or sys.stdin.buffer.read().decode("utf-8")
    if sys.platform == "darwin":
        from Foundation import NSBundle, NSProcessInfo

        NSProcessInfo.processInfo().setProcessName_("Agenting Desk")
        NSBundle.mainBundle().infoDictionary()["CFBundleName"] = "Agenting Desk"

    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["ALLOW_FILE_URLS"] = False
    live = urlsplit(target).scheme == "http"
    if live and urlsplit(target).hostname != "127.0.0.1":
        raise ValueError("Expected a local workspace.")
    from .config import Paths

    size_file = Paths.discover().output_dir / "window-size"
    width, height = 1320, 840
    x = y = None
    try:
        w, h, *point = map(int, size_file.read_text().split())
        if 680 <= w <= 7680 and 480 <= h <= 4320:
            width, height = w, h
        if len(point) == 2 and any(
            screen.x <= point[0] <= screen.x + screen.width - 160
            and screen.y <= point[1] <= screen.y + screen.height - 80
            for screen in webview.screens
        ):
            x, y = point
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    window = webview.create_window(
        "Agenting Desk",
        url=target if live else None,
        html=None if live else Path(target).read_text(encoding="utf-8"),
        width=width,
        height=height,
        x=x,
        y=y,
        min_size=(680, 480),
        text_select=True,
    )

    if window is None:
        raise RuntimeError("Could not create the desktop window.")

    def loaded() -> None:
        # The first page redeems the one-time URL and redirects to the workspace.
        if (
            not ready.exists()
            and ready.parent.exists()
            and window.evaluate_js('Boolean(document.querySelector("[data-canvas-mount]"))')
        ):
            ready.touch()

    def remember_size() -> None:
        try:
            size_file.parent.mkdir(parents=True, exist_ok=True)
            size_file.write_text(f"{int(window.width)} {int(window.height)} {int(window.x)} {int(window.y)}")
        except (OSError, TypeError, ValueError):
            pass

    window.events.closing += remember_size
    window.events.loaded += loaded
    icon = {"darwin": "desk.icns", "win32": "desk.ico"}.get(sys.platform, "desk.png")
    webview.start(
        gui="qt" if sys.platform.startswith("linux") else None,
        private_mode=False,
        icon=str(Path(__file__).with_name(icon)),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(worker())
