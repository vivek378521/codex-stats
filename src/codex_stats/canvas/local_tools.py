"""Local project inspection and explicit desktop actions."""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def checkout(path: str) -> Path:
    root = Path(path).expanduser().resolve()
    return next((p for p in (root, *root.parents) if (p / ".git").exists()), root)


def conflicts(registry, directory):
    root = checkout(directory)
    with registry.lock:
        running = [
            (t.session, t.info.get("directory"), t.info["label"])
            for t in registry.items.values()
            if t.process.poll() is None
        ]
    with registry.index.condition:
        records = [
            (key, registry.index.directories[source].get(key), row["source_label"])
            for source, group in registry.index.rows.items()
            for key, row in group.items()
            if row["status"]["state"] in ("working", "waiting", "repeating") and not row["is_subagent"]
        ]
    linked = {key for key, _, _ in running if key}
    labels = [label for _, path, label in running if path and checkout(path) == root]
    labels.extend(
        label
        for key, path, label in records
        if key not in linked and path and Path(path).is_dir() and checkout(path) == root
    )
    return dict(agents=labels, git=(root / ".git").exists())


def open_project(directory, editor, name=""):
    root = checkout(directory)
    target = (root / name).resolve()
    if not Path(directory).expanduser().is_dir() or not target.is_relative_to(root) or (name and not target.is_file()):
        raise ValueError("Select an existing project file.")
    if editor in ("code", "cursor"):
        binary = shutil.which(editor)
        if not binary:
            raise ValueError("Install the editor’s command-line launcher first.")
        args = [binary, str(target if name else Path(directory).expanduser().resolve())]
    elif editor == "folder" and not name:
        if sys.platform == "win32":
            os.startfile(str(Path(directory).resolve()))
            return {}
        args = ["open" if sys.platform == "darwin" else "xdg-open", str(Path(directory).expanduser().resolve())]
    else:
        raise ValueError("Choose an editor or the project folder.")
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {}


def attachment(cache, body):
    data = base64.b64decode(body["data"], validate=True)
    if not data or len(data) > 5 * 1024 * 1024:
        raise ValueError("Choose a file up to 5 MB.")
    suffix = Path(body["name"]).suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".md", ".txt", ".json", ".csv", ".log"}:
        suffix = ".txt"
    folder = cache / "attachments"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, suffix=suffix, delete=False) as f:
        f.write(data)
    return {"path": f.name}


def edit_paths(detail):
    base = Path(detail.session.cwd)
    for name in [e.path for e in detail.file_edits] + [c.file_path for c in detail.tool_calls if c.is_file_edit]:
        if name:
            yield os.path.normpath(base / name)


def overlaps(index):
    """Report shared edit paths only for sessions with active signals."""
    with index.condition:
        active = [
            (key, index.details[source][key])
            for source, group in index.rows.items()
            for key, row in group.items()
            if row["status"]["state"] in ("working", "waiting", "repeating") and key in index.details.get(source, {})
        ]
    owners = {}
    for key, detail in active:
        for name in edit_paths(detail):
            owners.setdefault(name, set()).add(key)
    counts = {}
    for keys in owners.values():
        if len(keys) > 1:
            for key in keys:
                counts[key] = counts.get(key, 0) + 1
    return counts
