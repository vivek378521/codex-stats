from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "packaging" / "launcher.py"
DIST = ROOT / "dist" / "desktop"
APPS = DIST / "apps"
ARTIFACTS = DIST / "artifacts"
WORK = ROOT / "build" / "desktop"


def _run(command: list[str]) -> None:
    print("+ " + " ".join(command), flush=True)
    subprocess.run(command, check=True)


def _project_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def _set_macos_version(app: Path) -> None:
    plist = app / "Contents" / "Info.plist"
    version = _project_version()
    for key in ("CFBundleShortVersionString", "CFBundleVersion"):
        _run(["plutil", "-replace", key, "-string", version, str(plist)])
    _run(["codesign", "--force", "--deep", "--sign", "-", str(app)])


def _platform_label() -> str:
    machine = platform.machine().lower()
    if sys.platform == "darwin":
        arch = "arm64" if machine in {"arm64", "aarch64"} else "x86_64"
        return f"macOS-{arch}"
    if sys.platform == "win32":
        arch = "arm64" if machine in {"arm64", "aarch64"} else "x64"
        return f"Windows-{arch}"
    arch = "arm64" if machine in {"arm64", "aarch64"} else "x64"
    return f"Linux-{arch}"


def _build(name: str) -> Path:
    APPS.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        name,
        "--distpath",
        str(APPS),
        "--workpath",
        str(WORK),
        "--specpath",
        str(WORK),
        "--paths",
        str(ROOT / "src"),
        "--collect-submodules=zstandard",
        "--collect-data=codex_stats",
    ]
    if sys.platform == "darwin":
        command.extend(["--osx-bundle-identifier", "dev.codexstats.app"])
    if sys.platform in ("darwin", "win32"):
        icon = "desk.icns" if sys.platform == "darwin" else "desk.ico"
        command.extend(["--icon", str(ROOT / "src" / "codex_stats" / icon)])
    command.append(str(ENTRY))
    _run(command)
    if sys.platform == "darwin":
        app = APPS / f"{name}.app"
        _set_macos_version(app)
        return app
    return APPS / name


def _zip_directory(directory: Path, destination: Path) -> None:
    shutil.make_archive(
        str(destination.with_suffix("")),
        "zip",
        root_dir=directory.parent,
        base_dir=directory.name,
    )


def _tar_directory(directory: Path, destination: Path) -> None:
    with tarfile.open(destination, "w:gz") as archive:
        archive.add(directory, arcname=directory.name)


def _package_macos(app: Path, base: Path) -> list[Path]:
    zip_path = base.with_suffix(".zip")
    _run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(app), str(zip_path)])
    dmg_path = base.with_suffix(".dmg")
    _run(
        [
            "hdiutil",
            "create",
            "-volname",
            "Agenting Desk",
            "-srcfolder",
            str(app),
            "-ov",
            "-format",
            "UDZO",
            str(dmg_path),
        ]
    )
    return [zip_path, dmg_path]


def _package(output: Path, label: str) -> list[Path]:
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    base = ARTIFACTS / f"AgentingDesk-{label}"
    if sys.platform == "darwin":
        return _package_macos(output, base)
    if sys.platform == "win32":
        archive = base.with_suffix(".zip")
        _zip_directory(output, archive)
        return [archive]
    archive = base.with_suffix(".tar.gz")
    _tar_directory(output, archive)
    return [archive]


def main() -> int:
    parser = argparse.ArgumentParser(description="Build standalone Agenting Desk desktop bundles.")
    parser.add_argument("--name", default="AgentingDesk")
    parser.add_argument("--no-archive", action="store_true")
    args = parser.parse_args()

    for path in (APPS, ARTIFACTS):
        if path.exists():
            shutil.rmtree(path)

    output = _build(args.name)
    print(f"Built {output}")
    if args.no_archive:
        return 0

    label = _platform_label()
    archives = _package(output, label)
    for archive in archives:
        print(f"Packaged {archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
