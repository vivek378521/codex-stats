"""Local discovery for a running workspace, scoped to one user's cache."""

from __future__ import annotations

import os
import re
import socket
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Iterator

from ..config import Paths


def _directory(paths: Paths) -> Path:
    # UNIX socket paths are limited to about 100 bytes, including on macOS.
    scope = sha256(os.fsencode(paths.dashboard_file.resolve())).hexdigest()[:24]
    directory = Path("/tmp") / f"codex-stats-{os.getuid()}-{scope}"
    directory.mkdir(mode=0o700, exist_ok=True)
    stat = directory.lstat()
    if directory.is_symlink() or stat.st_uid != os.getuid() or stat.st_mode & 0o077:
        raise PermissionError("Unsafe workspace socket directory")
    return directory


@contextmanager
def startup(paths: Paths) -> Iterator[None]:
    if os.name != "posix":
        yield
        return
    import fcntl

    with (_directory(paths) / "startup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def reconnect(paths: Paths) -> str | None:
    if os.name != "posix":
        return None
    path = _directory(paths) / "workspace.sock"
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        try:
            client.connect(str(path))
        except (ConnectionRefusedError, FileNotFoundError):
            return None
        with client.makefile("rb") as stream:
            url = stream.readline(256).strip()
        if not re.fullmatch(rb"http://127\.0\.0\.1:[0-9]{1,5}/#[A-Za-z0-9_-]{43}", url):
            raise OSError("Invalid workspace response.")
        return url.decode("ascii")


@contextmanager
def listener(paths: Paths) -> Iterator[socket.socket | None]:
    if os.name != "posix":
        yield None
        return
    path = _directory(paths) / "workspace.sock"
    # The launching process holds the startup lock and has checked for a live peer.
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as sock:
        sock.bind(str(path))
        inode = path.stat().st_ino
        try:
            sock.listen(8)
            yield sock
        finally:
            try:
                if path.stat().st_ino == inode:
                    path.unlink()
            except FileNotFoundError:
                pass
