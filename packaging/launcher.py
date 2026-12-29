from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path


def _show_error(message: str) -> None:
    if sys.platform == "darwin":
        escaped = message.replace("\\", "\\\\").replace('"', '\\"')
        subprocess.run(
            ["osascript", "-e", f'display alert "Agenting Desk" message "{escaped}" as critical'],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(0, message, "Agenting Desk", 0x10)
        return
    if shutil.which("zenity"):
        subprocess.run(
            ["zenity", "--error", "--title", "Agenting Desk", "--text", message],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _report_crash(error: BaseException) -> Path:
    log_path = Path.home() / ".cache" / "codex-stats" / "desktop-error.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(
        json.dumps(
            {
                "error": repr(error),
                "traceback": traceback.format_exc(),
                "argv": sys.argv,
                "executable": sys.executable,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return log_path


def main() -> int:
    try:
        if sys.argv[1:] == ["--workspace-window"] and "CODEX_STATS_WINDOW_READY" in os.environ:
            from codex_stats.desktop import worker

            return worker()
        if sys.argv[1:] == ["--canvas-worker"] and "CODEX_STATS_READY" in os.environ:
            from codex_stats.canvas.server import worker

            return worker()
        from codex_stats.cli import main as cli_main

        return cli_main(sys.argv[1:])
    except SystemExit as error:
        code = error.code
        return code if isinstance(code, int) else 0
    except BaseException as error:
        log_path = _report_crash(error)
        _show_error(f"Agenting Desk could not start.\n\nDetails were written to:\n{log_path}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
