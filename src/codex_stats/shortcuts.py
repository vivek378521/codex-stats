"""Per-user desktop launchers for the installed CLI."""

import os
import plistlib
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path


def ensure_shortcut() -> None:
    if getattr(sys, "frozen", False) or not sys.argv:
        return
    command = Path(sys.argv[0]).absolute()
    if sys.platform == "win32" and command.suffix == "":
        command = command.with_suffix(".exe")
    if command.name not in {"agenting-desk", "agenting-desk.exe"} or not command.is_file():
        return
    # Preserve pipx's public symlink across environment replacements.
    home = Path.home()
    if sys.platform == "darwin":
        _mac(command, home)
    elif sys.platform.startswith("linux"):
        data = Path(os.environ.get("XDG_DATA_HOME", ""))
        _linux(command, data if data.is_absolute() else home / ".local/share")
    elif sys.platform == "win32" and os.environ.get("APPDATA"):
        _windows(command, Path(os.environ["APPDATA"]))


def _mac_icon(bundle: Path) -> None:
    info = bundle / "Contents/Info.plist"
    icon = bundle / "Contents/Resources/desk.icns"
    if not info.is_file() or icon.is_file():
        return
    try:
        metadata = plistlib.loads(info.read_bytes())
    except plistlib.InvalidFileException:
        return
    if not isinstance(metadata, dict) or metadata.get("CFBundleIdentifier") != "tech.agenting.desk.launcher":
        return
    if metadata.get("CFBundleIconFile") not in (None, icon.name):
        return
    icon.parent.mkdir(exist_ok=True)
    icon.write_bytes(Path(__file__).with_name(icon.name).read_bytes())
    metadata["CFBundleIconFile"] = icon.name
    with tempfile.NamedTemporaryFile(dir=info.parent, delete=False) as tmp:
        plistlib.dump(metadata, tmp)
    Path(tmp.name).replace(info)
    os.utime(bundle)


def _mac(command: Path, home: Path) -> None:
    app = home / "Applications/Agenting Desk.app"
    if os.path.lexists(app):
        if not app.is_symlink():
            _mac_icon(app)
        return
    app.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=app.parent) as tmp:
        bundle = Path(tmp) / app.name
        executable = bundle / "Contents/MacOS/agenting-desk"
        executable.parent.mkdir(parents=True)
        (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps({
            "CFBundleExecutable": executable.name,
            "CFBundleIdentifier": "tech.agenting.desk.launcher",
            "CFBundleName": "Agenting Desk",
            "CFBundlePackageType": "APPL",
            "CFBundleVersion": "1",
        }))
        executable.write_text(
            '#!/bin/sh\ncd "$HOME" || exit 1\n'
            'export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin"\n'
            f'exec {shlex.quote(str(command))}\n', encoding="utf-8"
        )
        executable.chmod(0o755)
        _mac_icon(bundle)
        bundle.rename(app)


def _linux(command: Path, data: Path) -> None:
    entry = data / "applications/agenting-desk.desktop"
    if os.path.lexists(entry):
        return
    entry.parent.mkdir(parents=True, exist_ok=True)
    # Exec quoting is parsed after desktop entry string escapes.
    path = str(command).replace("%", "%%")
    for char in ('\\', '"', '$', '`'):
        path = path.replace(char, '\\' + char)
    path = path.replace('\\', '\\\\')
    icon = Path(__file__).with_name("desk.png")
    with entry.open("x", encoding="utf-8") as stream:
        stream.write(
            "[Desktop Entry]\nType=Application\nName=Agenting Desk\n"
            f'Exec="{path}"\nIcon={icon}\nTerminal=false\nCategories=Development;\n'
        )


def _windows(command: Path, data: Path) -> None:
    link = data / "Microsoft/Windows/Start Menu/Programs/Agenting Desk.lnk"
    if os.path.lexists(link):
        return
    link.parent.mkdir(parents=True, exist_ok=True)
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run(
        [str(powershell), "-NoProfile", "-NonInteractive", "-Command",
         "$ErrorActionPreference='Stop';"
         "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:DESK_LINK);"
         "$s.TargetPath=$env:DESK_COMMAND; $s.WorkingDirectory=$env:USERPROFILE;"
         "$s.IconLocation=$env:DESK_ICON; $s.WindowStyle=7; $s.Save()"],
        env={**os.environ, "DESK_COMMAND": str(command),
             "DESK_ICON": str(Path(__file__).with_name("desk.ico")), "DESK_LINK": str(link)},
        check=True, timeout=10, creationflags=0x08000000,
    )
