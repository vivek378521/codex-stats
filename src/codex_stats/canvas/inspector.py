"""On-demand user-facing dialogue. Exclude system, reasoning and tool events."""

from __future__ import annotations

import json
from collections import deque
from io import StringIO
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


def messages(source: str, path: Path, root: Path, before: int | None = None) -> dict[str, Any]:
    if source not in ("codex", "claude", "dsh") or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Unavailable transcript")
    page: deque[dict[str, Any]] = deque(maxlen=30)
    dialogue = CodexDialogue()
    count = 0
    with (
        StringIO(_read_log_text(path) or "") if source == "dsh" else path.open(encoding="utf-8", errors="replace")
    ) as lines:
        for line in lines:
            if before is not None and count >= before:
                break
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
                page.append({"role": role, "text": text.strip()[:4000]})
                count += 1
    return {"messages": list(page), "before": count - len(page) or None}
