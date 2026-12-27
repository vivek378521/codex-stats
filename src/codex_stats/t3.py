"""Read local T3 Code metadata after native ingestion, without reading messages."""

from __future__ import annotations

import json
import os
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from .ingest import resolve_max_sessions
from .models import SessionDetails, SessionRecord, SourceHealth
from .sources import Source, _dt_from_iso

_DRIVERS = {"claudeAgent": "claude", "claude": "claude", "codex": "codex", "opencode": "opencode"}
_THREADS = "orchestration_v2_projection_provider_threads"
_TURNS = "orchestration_v2_projection_provider_turns"


def _read(db: sqlite3.Connection, links: set, turns: dict) -> None:
    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "provider_session_runtime" in tables:
        # V1 Claude cursors store T3's own thread id separately from the resume id.
        for driver, cursor in db.execute(
            "SELECT provider_name, resume_cursor_json FROM provider_session_runtime "
            "WHERE json_valid(resume_cursor_json)"
        ):
            value = json.loads(cursor)
            if driver in _DRIVERS and isinstance(value, dict):
                source_key = _DRIVERS[driver]
                native = value.get("resume" if source_key == "claude" else "threadId")
                if isinstance(native, str) and native:
                    links.add((source_key, native))
    if _THREADS not in tables:
        return
    threads = {}
    for thread, driver, native in db.execute(f"""
        SELECT provider_thread_id, COALESCE(json_extract(payload_json, '$.nativeThreadRef.driver'), provider),
               json_extract(payload_json, '$.nativeThreadRef.nativeId')
        FROM {_THREADS} WHERE json_valid(payload_json)
    """):
        if isinstance(driver, str) and driver:
            source = _DRIVERS.get(driver, driver)
            threads[thread] = (source, native)
            if isinstance(native, str) and native:
                links.add((source, native))
    if _TURNS not in tables:
        return
    for row in db.execute(f"""
        SELECT provider_thread_id, provider_turn_id, started_at, completed_at,
               json_extract(payload_json, '$.nativeThreadRef.nativeId'),
               json_extract(payload_json, '$.nativeTurnRef.nativeId'),
               json_extract(payload_json, '$.model'),
               json_extract(payload_json, '$.turnTokenUsage')
        FROM {_TURNS} WHERE json_valid(payload_json)
    """):
        thread, turn_id, start, end, native, turn, model, raw = row
        if thread not in threads:
            continue
        driver, default_id = threads[thread]
        native = native or default_id
        if not isinstance(native, str) or not native:
            continue
        key = (driver, native)
        links.add(key)
        if not isinstance(raw, str) or not raw.startswith("{") or not isinstance(start, str):
            continue
        usage = json.loads(raw)
        at = _dt_from_iso(start)
        if (
            not at
            or usage.get("usageStatus") != "complete"
            or usage.get("usageScope") != "main_agent"
            or usage.get("localCommand")
        ):
            continue
        counts = [usage.get("inputTokens"), usage.get("outputTokens"), usage.get("cachedInputTokens", 0)]
        if any(type(n) is not int or n < 0 for n in counts) or counts[2] > counts[0]:
            continue
        models = usage.get("models")
        if not model and isinstance(models, list) and len(models) == 1:
            model = models[0]
        finished = _dt_from_iso(end) if isinstance(end, str) else None
        turn_key = ("native", turn) if isinstance(turn, str) and turn else ("t3", turn_id)
        turns[key][turn_key] = (at, finished or at, model if isinstance(model, str) else None, *counts)


def merge_t3(sources: list[Source], rows: dict[str, list[SessionDetails]], health: list[SourceHealth]) -> None:
    """Native logs win. Never add a second session for a matched driver and id."""
    root = Path(os.environ.get("CODEX_STATS_T3_HOME", "~/.t3")).expanduser() / "userdata"
    links: set[tuple[str, str]] = set()
    turns: dict = defaultdict(dict)
    errors = []
    for name in ("state.sqlite", "statev2.sqlite"):
        path = root / name
        if not path.is_file():
            continue
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                db.execute("BEGIN")
                _read(db, links, turns)
        except (sqlite3.Error, ValueError) as exc:
            errors.append(f"{name}: {exc}")
    if not links and not errors:
        return

    matched = 0
    for source, details in list(rows.items()):
        if source == "t3":
            continue
        updated = []
        for detail in details:
            key = (detail.session.source, detail.session.session_id)
            if key in links:
                turns.pop(key, None)
                matched += 1
                detail = replace(detail, t3_linked=True)
            updated.append(detail)
        rows[source] = updated

    extra: list[SessionDetails] = []
    for (driver, native), group in turns.items():
        starts, ends, models, inputs, outputs, cached = zip(*group.values())
        tokens = sum(inputs) + sum(outputs)
        if not tokens:
            continue
        by_model: Counter[str | None] = Counter()
        for model, incoming, outgoing in zip(models, inputs, outputs):
            by_model[model] += incoming + outgoing
        session = SessionRecord(
            source="t3",
            session_id=f"t3:{driver}:{native}",
            created_at=min(starts),
            updated_at=max(ends),
            cwd="T3 Code",
            model=by_model.most_common(1)[0][0],
            model_provider="t3",
            tokens_used=tokens,
            rollout_path=root / "statev2.sqlite",
            git_branch=None,
            git_origin_url=None,
        )
        extra.append(
            SessionDetails(
                session=session,
                request_count=len(group),
                input_tokens=sum(inputs),
                output_tokens=sum(outputs),
                cached_input_tokens=sum(cached),
                reasoning_output_tokens=None,
                total_tokens_from_rollout=tokens,
                started_at=min(starts),
                request_times=tuple(sorted(int(at.timestamp()) for at in starts)),
                t3_linked=True,
                model_tokens=tuple(by_model.items()),
            )
        )
    if extra:
        extra.sort(key=lambda item: item.session.updated_at, reverse=True)
        limit = resolve_max_sessions()
        if limit:
            extra = extra[:limit]
        rows["t3"] = extra
        sources.append(
            Source("t3", "T3 Code", "Complete T3 turns without a matching native log.", True, str(root), lambda: extra)
        )
    health.append(
        SourceHealth(
            "t3",
            "T3 Code",
            True,
            str(root),
            len(extra),
            note=f"{matched} linked sessions counted under their native tools.",
            error="; ".join(errors) or None,
        )
    )
