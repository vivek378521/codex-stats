"""On-demand local search. The index lives only in the dashboard worker."""

from __future__ import annotations

import re
import sqlite3
import threading
from pathlib import Path

from ..dsh_ingest import dsh_sessions_dir
from ..sources import _claude_projects_dir
from .inspector import database_dialogue, file_dialogue


def dialogue(index, key, detail):
    source, _, identifier = key.partition(":")
    path = detail.session.rollout_path
    if not path:
        return
    if source in ("opencode", "hermes"):
        yield from database_dialogue(source, Path(path), identifier)
    else:
        root = {"codex": index.paths.codex_home, "claude": _claude_projects_dir(), "dsh": dsh_sessions_dir()}[source]
        yield from file_dialogue(source, Path(path), root)


def entries(index, key, detail):
    for edit in detail.file_edits:
        yield "file", edit.path, None
    for call in detail.tool_calls:
        yield "tool", " ".join(filter(None, (call.name, call.verb, call.file_path, call.status))), None
    for position, (role, text) in enumerate(dialogue(index, key, detail), 1):
        yield role, text, position


class History:
    def __init__(self):
        self.lock = threading.Lock()
        self.db = None
        self.versions = {}
        self.skipped = set()

    def clear(self):
        with self.lock:
            if self.db is not None:
                self.db.close()
                self.db = None
            self.versions.clear()
            self.skipped.clear()
        return {}

    def search(self, index, body):
        tokens = re.findall(r"\w+", str(body["query"])[:200])[:12]
        if not tokens:
            raise ValueError("Enter a word to search.")
        excluded = set(body.get("exclude", []))
        with self.lock:
            if self.db is None:
                db = sqlite3.connect(":memory:", check_same_thread=False)
                db.execute("PRAGMA temp_store=MEMORY")
                # Limit the database to 256 MiB even for very large histories.
                db.execute("PRAGMA page_size=4096")
                db.execute("PRAGMA max_page_count=65536")
                try:
                    db.execute(
                        "CREATE VIRTUAL TABLE docs USING fts5(session UNINDEXED, role UNINDEXED, content, position UNINDEXED)"
                    )
                except sqlite3.OperationalError as exc:
                    db.close()
                    raise ValueError("This Python installation needs SQLite FTS5 for transcript search.") from exc
                self.db = db
            db = self.db
            with index.condition:
                rows = {
                    key: (row, index.details[source][key])
                    for source, group in index.rows.items()
                    for key, row in group.items()
                    if row["project_key"] not in excluded and key in index.details.get(source, {})
                }

            def signature(row):
                return tuple(row.get(k) for k in ("revision", "updated_at", "tool_count", "requests", "total_tokens"))

            changed = [k for k, (r, _) in rows.items() if self.versions.get(k) != signature(r)]
            changed.sort(key=lambda k: rows[k][0]["updated_at"] or "", reverse=True)
            stale = self.versions.keys() - rows.keys()
            stale.update(k for k in changed if k in self.versions)
            if stale:
                db.executemany("DELETE FROM docs WHERE session=?", ((k,) for k in stale))
                for key in stale:
                    self.versions.pop(key, None)
                    self.skipped.discard(key)
            for key in changed[:12]:
                row, detail = rows[key]
                try:
                    with db:
                        db.executemany(
                            "INSERT INTO docs VALUES(?,?,?,?)",
                            ((key, *item) for item in entries(index, key, detail)),
                        )
                except sqlite3.OperationalError as exc:
                    if exc.sqlite_errorcode == sqlite3.SQLITE_FULL:
                        raise ValueError("Index full. Exclude large projects under Local search settings.") from exc
                    raise
                except (KeyError, OSError, ValueError, RecursionError):
                    self.skipped.add(key)
                self.versions[key] = signature(row)
            query = " AND ".join('"' + word + '"*' for word in tokens)
            hits = []
            seen = set()
            for key, role, excerpt, position in db.execute(
                "SELECT session, role, snippet(docs,2,'','',' … ',24), position FROM docs WHERE docs MATCH ? ORDER BY rank",
                (query,),
            ):
                if key in seen or key not in rows:
                    continue
                seen.add(key)
                hits.append(dict(id=key, role=role, text=excerpt[:500], position=position))
                if len(hits) == 30:
                    break
            return dict(hits=hits, indexed=len(self.versions), total=len(rows), skipped=len(self.skipped))
