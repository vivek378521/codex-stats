"""Local, single-session exports from the private workspace index."""

from __future__ import annotations

import base64
import csv
import json
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..models import SessionDetails
from .inspector import database_dialogue, file_dialogue


def _raw_database(source: str, path: Path, session: str, folder: Path) -> None:
    # Never copy a shared database. Use one read transaction and fixed table names.
    tables = ("message", "part") if source == "opencode" else ("messages",)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        for table in tables:
            with (folder / f"{table}.jsonl").open("w", encoding="utf-8") as log:
                for row in db.execute(f"SELECT * FROM {table} WHERE session_id = ?", (session,)):
                    data = {
                        k: {"base64": base64.b64encode(v).decode()} if isinstance(v, bytes) else v
                        for k, v in dict(row).items()
                    }
                    print(json.dumps(data, ensure_ascii=False), file=log)


def export_session(row: dict[str, Any], detail: SessionDetails, root: Path, *, raw: bool) -> Path:
    source = detail.session.source
    session = detail.session.session_id
    path = detail.session.rollout_path.resolve(strict=True)
    if not path.is_file() or not path.is_relative_to(root.resolve()):
        raise ValueError("Unavailable session")
    database = source in ("opencode", "hermes")
    if not database and not path.name.endswith((".jsonl", ".jsonl.zstd")):
        raise ValueError("Unavailable log")
    now = datetime.now(UTC)
    project = re.sub(r"[^A-Za-z0-9_-]+", "-", row["project_name"]).strip("-")[:48] or "session"
    parent = Path.home() / "Downloads" / "Agenting Desk"
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f"{now:%Y-%m-%d_%H%M%S}-{project}-{source}-", dir=parent))
    try:
        dialogue = database_dialogue(source, path, session) if database else file_dialogue(source, path, root)
        count = 0
        with (folder / "conversation.txt").open("w", encoding="utf-8") as transcript:
            for role, text in dialogue:
                print(f"--- {role.upper()} ---\n{text}\n", file=transcript)
                count += 1
        row = dict(
            row,
            cache_write_tokens=detail.cache_write_tokens,
            reasoning_output_tokens=detail.reasoning_output_tokens,
            model_tokens=detail.model_tokens,
            peak_context_tokens=detail.peak_context_tokens,
            compaction_events=[event.to_dict() for event in detail.compaction_events],
            file_edits=[edit.to_dict() for edit in detail.file_edits],
            edit_totals=detail.opencode_summary,
        )
        with (folder / "tools.jsonl").open("w", encoding="utf-8") as tools:
            for call in detail.tool_calls:
                print(json.dumps(call.to_dict(), ensure_ascii=False), file=tools)
        (folder / "session.json").write_text(json.dumps(row, indent=2, ensure_ascii=False), encoding="utf-8")
        fields = (
            "requests",
            "input_tokens",
            "cached_input_tokens",
            "output_tokens",
            "total_tokens",
            "cache_write_tokens",
            "reasoning_output_tokens",
            "cost_usd",
            "duration_seconds",
            "tool_count",
            "tool_errors",
            "compactions",
        )
        with (folder / "usage.csv").open("w", newline="", encoding="utf-8") as usage:
            writer = csv.writer(usage)
            writer.writerow(fields)
            writer.writerow(row.get(field) for field in fields)
        if raw:
            if database:
                _raw_database(source, path, session, folder)
            else:
                shutil.copyfile(path, folder / ("events.jsonl.zstd" if path.suffix == ".zstd" else "events.jsonl"))
        cost = row.get("cost_usd")
        duration = row.get("duration_seconds")
        summary = [
            row["title"],
            f"Project: {row['project_name']}",
            f"Agent: {row['source_label']}",
            f"Model: {row.get('model') or 'Unknown'}",
            f"Session: {session}",
            f"Exported: {now.isoformat()}",
            f"Duration: {duration} seconds" if duration is not None else "Duration: not recorded",
            f"Visible messages: {count}",
            f"Requests: {row['requests']}",
            f"Tokens: {row['total_tokens']:,}",
            f"Cost: ${cost:.4f} ({row['cost_basis']})" if cost is not None else "Cost: not recorded",
            f"Tools: {row['tool_count']} calls, {row['tool_errors']} errors",
            "Raw logs included." if raw else "Raw logs omitted.",
            "Session snapshot only. Blank usage fields were not recorded. See tools.jsonl for all indexed calls.",
        ]
        (folder / "summary.txt").write_text("\n".join(summary) + "\n", encoding="utf-8")
        return folder
    except Exception:
        shutil.rmtree(folder)
        raise
