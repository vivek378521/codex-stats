"""Read-only change detection. Each source runs independently of the others."""

from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..config import Paths, PricingConfig, load_pricing_or_default
from ..dsh_ingest import _parse_session_file, dsh_session_files, dsh_sessions_dir
from ..ingest import iter_sessions
from ..models import SessionDetails, SessionRecord
from ..sources import (
    _claude_projects_dir,
    _hermes_home,
    _ingest_hermes,
    _ingest_opencode,
    _opencode_root,
    _parse_claude_session,
)
from .rollout import Rollout
from .signals import _time, message_signals
from .snapshot import _session_snapshot, session_entries

INTERVAL = 0.4
SOURCES = ("codex", "claude", "dsh", "opencode", "hermes")
Stamp = tuple[int, int, int]
Rows = dict[str, dict[str, Any]]


def _stamp(path: Path) -> Stamp:
    info = path.stat()
    return info.st_ino, info.st_size, info.st_mtime_ns


def _db_stamp(path: Path) -> tuple[Stamp, ...]:
    wal = Path(str(path) + "-wal")
    return (_stamp(path), _stamp(wal)) if wal.exists() else (_stamp(path),)


def _database(source: str, path: Path) -> list[SessionDetails]:
    table = "session" if source == "opencode" else "sessions"
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.2)) as db:
        columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        if not columns:
            raise sqlite3.DatabaseError("Missing session table")
        signals = message_signals(db, source)
        if source == "opencode" and "time_archived" in columns:
            for key, archived in db.execute("SELECT id, time_archived FROM session WHERE time_archived > 0"):
                if at := _time(archived, 1000):
                    signals[key] = ("session_ended", at)
    rows = _ingest_opencode(path, live=True) if source == "opencode" else _ingest_hermes(path, live=True)
    results = []
    for row in rows:
        signal = signals.get(row.session.session_id)
        if signal and row.last_turn_event != "session_ended":
            row = replace(row, last_turn_event=signal[0], last_turn_at=signal[1])
        results.append(row)
    return results


class SourceWatcher:
    def __init__(self, source: str, paths: Paths, pricing: PricingConfig) -> None:
        self.source = source
        self.paths = paths
        self.pricing = pricing
        self.records: dict[str, SessionDetails] = {}
        self.rendered: dict[str, tuple[SessionDetails, dict[str, Any]]] = {}
        self.stamps: dict[str, tuple[Stamp, SessionRecord | None]] = {}
        self.tails: dict[str, Rollout] = {}
        self.database_stamp: tuple[Stamp, ...] | None = None
        self.expiry = 0.0
        self.indexing = False
        self.degraded = False
        self.root = {
            "codex": paths.codex_home,
            "claude": _claude_projects_dir(),
            "dsh": dsh_sessions_dir(),
            "opencode": _opencode_root(),
            "hermes": _hermes_home(),
        }[source].resolve()

    def _files(self) -> Iterator[tuple[str, Path, SessionRecord | None]]:
        if self.source == "codex":
            for record in iter_sessions(self.paths, live=True):
                yield record.session_id, record.rollout_path, record
        elif self.source == "claude":
            candidates = list(self.root.glob("*/*.jsonl"))
            candidates.extend(self.root.glob("*/*/subagents/*.jsonl"))
            for path in sorted(candidates, key=lambda p: p.stat().st_mtime_ns, reverse=True):
                yield str(path), path, None
        else:
            for path in dsh_session_files(self.root):
                yield str(path), path, None

    def _read(self, key: str, path: Path, record: SessionRecord | None, stamp: Stamp) -> SessionDetails | None:
        if not path.resolve().is_relative_to(self.root):
            raise ValueError("Outside the source root")
        if record:
            last = self.stamps.get(key)
            if (
                not last
                or last[0][0] != stamp[0]
                or stamp[1] < last[0][1]
                or (stamp[1] == last[0][1] and stamp != last[0])
                or last[1] is None
                or record.rollout_path != last[1].rollout_path
            ):
                self.tails[key] = Rollout()
            tail = self.tails[key]
            if stamp != (0, 0, 0):
                tail.read(path)
            return tail.details(record)
        if self.source == "dsh":
            return _parse_session_file(path)
        detail = _parse_claude_session(path)
        if detail and path.parent.name == "subagents":
            parent = path.parent.parent.name
            detail = replace(
                detail, parent_session_id=parent, session=replace(detail.session, session_id=f"{parent}:{path.stem}")
            )
        return detail

    def _scan_files(self) -> bool:
        changed = False
        seen: set[str] = set()
        self.indexing = self.degraded = False
        deadline = None
        for key, path, record in self._files():
            seen.add(key)
            try:
                stamp = _stamp(path) if path.exists() else (0, 0, 0)
                if (stamp, record) == self.stamps.get(key):
                    continue
                # Backfill older logs in slices without delaying active files.
                if key not in self.stamps:
                    if deadline is None:
                        # Discovery may itself exceed the budget. Always make progress.
                        deadline = time.monotonic() + 0.22
                    elif time.monotonic() > deadline:
                        self.indexing = True
                        continue
                item = self._read(key, path, record, stamp)
                if item is None:
                    self.degraded = True
                    continue
                self.records[key] = item
                self.stamps[key] = (stamp, record)
                changed = True
            except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
                self.degraded = True
                self.stamps.pop(key, None)
        for key in self.records.keys() - seen:
            self.records.pop(key)
            self.stamps.pop(key, None)
            self.tails.pop(key, None)
            changed = True
        return changed

    def poll(self) -> Rows | None:
        now = datetime.now(UTC)
        if self.source in ("opencode", "hermes"):
            path = self.root / ("opencode.db" if self.source == "opencode" else "state.db")
            stamp = _db_stamp(path) if path.exists() else ()
            changed = stamp != self.database_stamp
            if changed:
                items = _database(self.source, path) if stamp else []
                self.records = {d.session.session_id: d for d in items}
                self.database_stamp = stamp
        else:
            changed = self._scan_files()
        if not changed and now.timestamp() < self.expiry:
            return None
        items = list(self.records.values())
        # File watchers retain immutable details for unchanged logs. Reuse their
        # serialized rows unless status can expire or a sibling changed the label.
        rendered = {}
        for detail, session_id, project, parent in session_entries(items):
            cached = self.rendered.get(session_id)
            if (
                cached and cached[0] is detail
                and detail.last_turn_event not in ("running", "input_requested")
                and cached[1]["project_name"] == project
                and cached[1]["parent_id"] == parent
            ):
                rendered[session_id] = cached
                continue
            row = _session_snapshot(
                detail, project_name=project, pricing=self.pricing, session_id=session_id,
                parent_id=parent, live_at=now,
            )
            rendered[session_id] = (detail, row.to_dict())
        self.rendered = rendered
        self.expiry = min(
            (
                d.last_turn_at.timestamp() + seconds
                for d in items
                if d.last_turn_at and d.last_turn_event in ("running", "input_requested")
                for seconds in [120 if d.last_turn_event == "running" else 86400]
                if d.last_turn_at.timestamp() + seconds > now.timestamp()
            ),
            default=float("inf"),
        )
        ordered = sorted(rendered.values(), key=lambda pair: (pair[1]["updated_at"] or "", pair[1]["id"]), reverse=True)
        return {row["id"]: row for _, row in ordered}


class LiveIndex:
    """Publish immutable per-source maps. Slow clients coalesce to the latest revision."""

    def __init__(self, paths: Paths) -> None:
        self.paths = paths
        self.pricing, _ = load_pricing_or_default(paths)
        self.condition = threading.Condition()
        self.stop = threading.Event()
        self.version = 0
        self.rows: dict[str, Rows] = {}
        self.health = dict.fromkeys(SOURCES, "indexing")
        self.directories: dict[str, dict[str, str]] = {}
        self.locations: dict[str, dict[str, Path]] = {}
        self.threads: list[threading.Thread] = []

    def start(self) -> None:
        for source in SOURCES:
            thread = threading.Thread(target=self._watch, args=(source,), daemon=True)
            self.threads.append(thread)
            thread.start()

    def _watch(self, source: str) -> None:
        watcher = SourceWatcher(source, self.paths, self.pricing)
        while not self.stop.is_set():
            try:
                rows = watcher.poll()
                health = "degraded" if watcher.degraded else "indexing" if watcher.indexing else "ready"
            except Exception:  # Retry a broken/locked source without clearing its last good view.
                rows, health = None, "degraded"
                watcher.expiry = 0
            with self.condition:
                if rows is not None or health != self.health[source]:
                    if rows is not None:
                        self.rows[source] = rows
                        self.directories[source] = {
                            key: detail.session.cwd for key, (detail, _) in watcher.rendered.items()
                        }
                        self.locations[source] = {
                            f"{source}:{d.session.session_id}": d.session.rollout_path for d in watcher.records.values()
                        }
                    self.health[source] = health
                    self.version += 1
                    self.condition.notify_all()
            self.stop.wait(INTERVAL)

    def changes(self, previous: dict[str, Rows], version: int) -> tuple[int, dict[str, Rows], dict[str, Any]]:
        with self.condition:
            self.condition.wait_for(lambda: self.version != version, timeout=3)
            current, revision, health = self.rows.copy(), self.version, self.health.copy()
        if revision == version:
            return revision, current, {}
        upsert: list[dict[str, Any]] = []
        removed: list[str] = []
        reset: list[str] = []
        for source, rows in current.items():
            before = previous.get(source, {})
            if before is rows:
                continue
            if source not in previous:
                reset.append(source)
            removed.extend(before.keys() - rows.keys())
            upsert.extend(row for key, row in rows.items() if before.get(key) != row)
        return revision, current, {"upsert": upsert, "removed": removed, "reset": reset, "health": health}
