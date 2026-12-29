from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SCHEME = "codexstats"
ACTIONS = frozenset({"calculate", "dashboard"})


def protocol_url(action: str) -> str:
    if action not in ACTIONS:
        raise ValueError(f"Unknown helper action: {action}")
    return f"{SCHEME}://{action}"


def protocol_action(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != SCHEME:
        raise ValueError(f"Expected a {SCHEME}:// URL.")
    action = (parsed.netloc or parsed.path.strip("/")).lower()
    if action not in ACTIONS:
        raise ValueError(f"Unknown helper action: {action}")
    return action


def install_protocol_handler() -> str:
    if sys.platform == "darwin":
        return _install_macos()
    if sys.platform == "win32":
        return _install_windows()
    return _install_linux()


def _command() -> str:
    executable = shlex.quote(str(Path(sys.executable).resolve()))
    return f'{executable} -m {__package__} --protocol-url "%1"'


def _install_macos() -> str:
    app = Path.home() / "Applications" / "codex-stats.app"
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True, exist_ok=True)
    plist = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleExecutable</key>
  <string>codex-stats-helper</string>
  <key>CFBundleIdentifier</key>
  <string>dev.codexstats.helper</string>
  <key>CFBundleName</key>
  <string>codex-stats</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleURLTypes</key>
  <array>
    <dict>
      <key>CFBundleURLName</key>
      <string>dev.codexstats</string>
      <key>CFBundleURLSchemes</key>
      <array>
        <string>codexstats</string>
      </array>
    </dict>
  </array>
</dict>
</plist>
"""
    (contents / "Info.plist").write_text(plist, encoding="utf-8")
    script = contents / "MacOS" / "codex-stats-helper"
    executable = shlex.quote(str(Path(sys.executable).resolve()))
    script.write_text(
        f'#!/bin/sh\n[ -n "$1" ] || exit 0\nexec {executable} -m {__package__} --protocol-url "$1"\n',
        encoding="utf-8",
    )
    script.chmod(0o755)
    _refresh_launch_services(app)
    return str(app)


def _refresh_launch_services(app: Path) -> None:
    candidates = (
        Path(
            "/System/Library/Frameworks/CoreServices.framework/Frameworks/"
            "LaunchServices.framework/Support/lsregister"
        ),
        Path(
            "/System/Library/Frameworks/CoreServices.framework/Versions/A/Frameworks/"
            "LaunchServices.framework/Versions/A/Support/lsregister"
        ),
    )
    for candidate in candidates:
        if candidate.exists():
            subprocess.run(
                [str(candidate), "-f", str(app)],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
    subprocess.run(
        ["open", "-a", str(app)],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _install_windows() -> str:
    winreg: Any = __import__("winreg")

    root = winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\codexstats")
    try:
        winreg.SetValueEx(root, "", 0, winreg.REG_SZ, "URL:codex-stats")
        winreg.SetValueEx(root, "URL Protocol", 0, winreg.REG_SZ, "")
        command_key = winreg.CreateKey(root, r"shell\open\command")
        try:
            winreg.SetValueEx(command_key, "", 0, winreg.REG_SZ, _command())
        finally:
            winreg.CloseKey(command_key)
    finally:
        winreg.CloseKey(root)
    return r"HKEY_CURRENT_USER\Software\Classes\codexstats"


def _install_linux() -> str:
    base = Path(os.environ.get("XDG_DATA_HOME", "~/.local/share")).expanduser()
    directory = base / "applications"
    directory.mkdir(parents=True, exist_ok=True)
    desktop = directory / "codex-stats.desktop"
    executable = shlex.quote(str(Path(sys.executable).resolve()))
    content = "\n".join(
        (
            "[Desktop Entry]",
            "Type=Application",
            "Name=codex-stats",
            "Comment=Calculate coding-agent token totals",
            f"Exec={executable} -m {__package__} --protocol-url %u",
            "MimeType=x-scheme-handler/codexstats;",
            "NoDisplay=true",
            "",
        )
    )
    desktop.write_text(content, encoding="utf-8")
    desktop.chmod(0o755)
    subprocess.run(["update-desktop-database", str(directory)], check=False, capture_output=True)
    subprocess.run(
        ["xdg-mime", "default", "codex-stats.desktop", "x-scheme-handler/codexstats"],
        check=False,
        capture_output=True,
    )
    return str(desktop)
