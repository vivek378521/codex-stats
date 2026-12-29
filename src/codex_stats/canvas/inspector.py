"""On-demand user-facing dialogue. Exclude system, reasoning and tool events."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Iterator
from io import StringIO
from itertools import islice
from pathlib import Path
from typing import Any

from ..codex_dialogue import CodexDialogue
from ..dsh_ingest import _read_log_text


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(
            block["text"]
            for block in value
            if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
        )
    return ""


def _message(source: str, event: dict[str, Any]) -> tuple[str, str]:
    kind = event.get("type")
    if source == "claude" and kind in ("user", "assistant") and not event.get("isMeta"):
        message = event.get("message")
        if isinstance(message, dict):
            return kind, _text(message.get("content"))
    if source == "dsh" and kind in ("user/message", "assistant/message"):
        data = event.get("data")
        if isinstance(data, dict):
            body = data.get("message")
            return kind.split("/")[0], _text(body.get("content") if isinstance(body, dict) else body)
    return "", ""


Dialogue = Iterator[tuple[str, str]]


def _page(dialogue: Dialogue, before: int | None) -> dict[str, Any]:
    page: deque[dict[str, str]] = deque(maxlen=30)
    count = 0
    for role, text in islice(dialogue, max(0, before) if before is not None else None):
        page.append({"role": role, "text": text[:4000]})
        count += 1
    return {"messages": list(page), "before": count - len(page) or None}


def messages(source: str, path: Path, root: Path, before: int | None = None) -> dict[str, Any]:
    return _page(file_dialogue(source, path, root), before)


def file_dialogue(source: str, path: Path, root: Path) -> Dialogue:
    if source not in ("codex", "claude", "dsh") or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Unavailable transcript")
    dialogue = CodexDialogue()
    data = _read_log_text(path) if source == "dsh" else None
    if source == "dsh" and data is None:
        raise ValueError("Unavailable transcript")
    with StringIO(data) if data is not None else path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(event, dict):
                continue
            if source == "codex":
                data = event.get("payload")
                if not isinstance(data, dict):
                    continue
                role, text = dialogue.read(event.get("type"), data) or ("", "")
            else:
                role, text = _message(source, event)
            if role and text.strip():
                yield role, text.strip()


def database_messages(source: str, path: Path, session: str, before: int | None = None) -> dict[str, Any]:
    return _page(database_dialogue(source, path, session), before)


def database_dialogue(source: str, path: Path, session: str) -> Dialogue:
    """Load only selected visible user/assistant text from the indexed database."""
    import sqlite3
    from contextlib import closing

    if source == "opencode":
        query = """
            SELECT json_extract(m.data, '$.role'), json_extract(p.data, '$.text')
            FROM message m JOIN part p ON p.message_id=m.id AND p.session_id=m.session_id
            WHERE m.session_id=? AND json_valid(m.data) AND json_valid(p.data)
              AND json_extract(m.data,'$.role') IN ('user','assistant')
              AND json_extract(p.data,'$.type')='text'
              AND coalesce(json_extract(p.data,'$.synthetic'),0)=0
              AND coalesce(json_extract(p.data,'$.ignored'),0)=0
            ORDER BY m.time_created, m.id, p.time_created, p.id
        """
    elif source == "hermes":
        query = """SELECT role, content FROM messages
                   WHERE session_id=? AND role IN ('user','assistant')
                   ORDER BY timestamp,id"""
    else:
        raise ValueError("Unsupported conversation")
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.3)) as db:
            for role, content in db.execute(query, (session,)):
                if not isinstance(content, str) or not content.strip():
                    continue
                if source == "hermes" and content.lstrip().startswith("["):
                    try:
                        blocks = json.loads(content)
                        if isinstance(blocks, list):
                            content = _text(blocks)
                    except ValueError:
                        pass
                if content.strip():
                    yield role, content.strip()
    except sqlite3.Error as exc:
        raise ValueError("Unavailable transcript") from exc
