"""Incremental Codex summaries. No full message bodies or command arguments in the index."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from ..codex_dialogue import CodexDialogue
from ..ingest import _TOOL_CALL_TYPES, _TOOL_OUTPUT_TYPES, _codex_call_status, _rollout_time, context_reading
from ..models import CompactionEvent, SessionDetails, SessionRecord, ToolCall, make_session_title
from ..repetition import CallStreak
from ..tools import make_tool_call


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


@dataclass
class Rollout:
    dialogue: CodexDialogue = field(default_factory=CodexDialogue)
    offset: int = 0
    started: datetime | None = None
    latest: datetime | None = None
    parent: str | None = None
    guardian_review: bool = False
    turn: str | None = None
    signal: str | None = None
    signal_at: datetime | None = None
    question: str | None = None
    title: str | None = None
    context_used: int | None = None
    context_limit: int | None = None
    compactions: list[CompactionEvent] = field(default_factory=list)
    requests: int = 0
    request_times: list[int | None] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    streak: CallStreak = field(default_factory=CallStreak)
    calls: list[ToolCall] = field(default_factory=list)
    pending: dict[str, int] = field(default_factory=dict)

    def read(self, path: Path) -> None:
        with path.open("rb") as stream:
            stream.seek(self.offset)
            for raw in stream:
                if not raw.endswith(b"\n"):
                    break  # Retry a torn line from the last complete byte offset.
                self.offset += len(raw)
                try:
                    event = json.loads(raw)
                except (ValueError, RecursionError):
                    continue
                if isinstance(event, dict) and isinstance(event.get("payload"), dict):
                    self.consume(event["payload"], event.get("type"), _rollout_time(event.get("timestamp")))

    def consume(self, data: dict[str, Any], kind: object, at: datetime | None) -> None:
        if kind == "session_meta":
            self.started = _rollout_time(data.get("timestamp")) or at
            source = data.get("source")
            agent = source.get("subagent") if isinstance(source, dict) else None
            self.guardian_review = isinstance(agent, dict) and agent.get("other") == "guardian"
            spawn = agent.get("thread_spawn") if isinstance(agent, dict) else None
            parent = spawn.get("parent_thread_id") if isinstance(spawn, dict) else None
            self.parent = parent if isinstance(parent, str) and parent.strip() else None
            return

        event = data.get("type")
        message = self.dialogue.read(kind, data)
        if message:
            event = "user_message" if message[0] == "user" else "agent_message"
        elif event in ("user_message", "agent_message"):
            return
        turn = data.get("turn_id")
        if event in ("task_started", "turn_started"):
            self.streak = CallStreak()
            self.turn = turn if isinstance(turn, str) else None
            self.question = None
        elif turn and self.turn and self.turn != turn:
            return
        if at and (not self.latest or at > self.latest):
            self.latest = at
        call_id = data.get("call_id")
        if event in ("task_complete", "turn_completed", "turn_aborted", "turn_failed"):
            self.signal, self.signal_at, self.question = event, at, None
            return
        if event == "user_message":
            self.streak = CallStreak()
            self.requests += 1
            self.request_times.append(int(at.timestamp()) if at else None)
            if self.title is None:
                self.title = make_session_title(message[1] if message else data.get("message"))
            self.question = None
        if event in _TOOL_CALL_TYPES and isinstance(data.get("name"), str):
            name = data["name"]
            self.streak.observe(name, data.get("arguments", data.get("input")))
            if isinstance(call_id, str):
                self.pending[call_id] = len(self.calls)
                if name == "request_user_input":
                    self.question = call_id
            self.calls.append(make_tool_call(name, None, status=_codex_call_status(data.get("status"), None)))
        elif event in _TOOL_OUTPUT_TYPES and isinstance(call_id, str):
            index = self.pending.pop(call_id, None)
            if index is None:
                return
            self.calls[index] = replace(self.calls[index], status=_codex_call_status(None, data.get("output")))
            if self.question == call_id:
                self.question = None
        elif event == "context_compacted":
            self.compactions.append(CompactionEvent(len(self.calls), pre_tokens=self.context_used))
            self.context_used = self.context_limit = None
            return
        elif event == "token_count":
            info = data.get("info")
            if isinstance(info, dict):
                self.context_used, self.context_limit = context_reading(info)
            usage = info.get("total_token_usage") if isinstance(info, dict) else None
            if isinstance(usage, dict) and usage:
                self.usage = usage
            if self.signal != "running":
                return  # Accounting can arrive after a terminal event.
        elif event not in ("task_started", "turn_started", "agent_message", "user_message"):
            return

        if self.question:
            if self.signal != "input_requested":
                self.signal, self.signal_at = "input_requested", at
        elif event == "user_message" and self.signal != "running":
            self.signal, self.signal_at = "user_message", at
        else:
            self.signal, self.signal_at = "running", at

    def details(self, record: SessionRecord) -> SessionDetails:
        return SessionDetails(
            session=replace(record, updated_at=max(record.updated_at, self.latest or record.updated_at)),
            started_at=self.started or record.created_at,
            context_used=self.context_used,
            context_limit=self.context_limit,
            compaction_events=tuple(self.compactions),
            request_count=self.requests,
            request_times=tuple(self.request_times),
            input_tokens=_count(self.usage.get("input_tokens")),
            output_tokens=_count(self.usage.get("output_tokens")),
            cached_input_tokens=_count(self.usage.get("cached_input_tokens")),
            reasoning_output_tokens=_count(self.usage.get("reasoning_output_tokens")),
            total_tokens_from_rollout=_count(self.usage.get("total_tokens")),
            tool_calls=tuple(self.calls),
            consecutive_calls=self.streak.count,
            parent_session_id=self.parent,
            guardian_review=self.guardian_review,
            last_turn_event=self.signal,
            last_turn_at=self.signal_at,
            title=self.title,
        )
