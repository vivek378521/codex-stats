"""Read the latest conversational event without retaining message bodies."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

Signal = tuple[str, datetime]


def _time(value: object, scale: int = 1) -> datetime | None:
    if not isinstance(value, (float, int)) or value <= 0:
        return None
    try:
        return datetime.fromtimestamp(value / scale, UTC)
    except (ValueError, OSError, OverflowError):
        return None


def message_signals(db: sqlite3.Connection, source: str) -> dict[str, Signal]:
    """Old schemas lacking reliable ordering or timestamps stay unconfirmed."""
    opencode = source == "opencode"
    table = "message" if opencode else "messages"
    columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
    required = {"time_created", "data"} if opencode else {"timestamp", "role"}
    if not (required | {"id", "session_id"}) <= columns:
        return {}

    if opencode:
        stamp = "time_created"
        updated = "time_updated" if "time_updated" in columns else stamp
        fields = f"""{updated}, json_extract(data,'$.role'), json_extract(data,'$.finish'),
                     json_extract(data,'$.time.completed'), json_extract(data,'$.error.name'), 0"""
        condition = "json_valid(data)"
    else:
        stamp = updated = "timestamp"
        finish = "finish_reason" if "finish_reason" in columns else "NULL"
        tools = "tool_calls IS NOT NULL AND tool_calls NOT IN ('', '[]', 'null')" if "tool_calls" in columns else "0"
        fields = f"{updated}, role, {finish}, NULL, NULL, {tools}"
        condition = "role IN ('assistant','user','tool')"
    # Rank IDs only. Fetch metadata for the last message per session.
    query = f"""
        WITH ranked AS (
            SELECT id, session_id, row_number() OVER (
                PARTITION BY session_id ORDER BY {stamp} DESC, id DESC
            ) AS position FROM {table}
        )
        SELECT m.session_id, {fields} FROM {table} m
        JOIN ranked r ON r.id=m.id AND r.session_id=m.session_id
        WHERE r.position=1 AND {condition}
    """
    signals = {}
    for key, updated_at, role, finish, completed, error, tools_pending in db.execute(query):
        at = _time(completed, 1000) or _time(updated_at, 1000 if opencode else 1)
        if not at:
            continue
        if role == "user":
            event = "user_message"
        elif role == "tool":
            event = "tool_result"
        elif role != "assistant":
            continue
        elif error or finish == "error":
            event = "turn_aborted" if error == "MessageAbortedError" else "turn_failed"
        elif finish in ("tool-calls", "tool_calls") or tools_pending:
            event = "running"
        elif finish in ("stop", "end_turn") and (not opencode or completed):
            event = "turn_completed"
        elif opencode and not completed and not finish:
            event = "running"
        else:
            event = "assistant_message"
        signals[key] = (event, at)
    return signals
