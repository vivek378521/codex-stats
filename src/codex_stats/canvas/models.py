from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class CanvasStatus:
    state: str
    reason: str
    at: str | None
    evidence: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CanvasSessionSnapshot:
    id: str
    source: str
    source_label: str
    project_key: str
    project_name: str
    title: str
    agent_name: str
    status: CanvasStatus
    model: str | None
    latest_action: str
    created_at: str | None
    updated_at: str | None
    ended_at: str | None
    duration_seconds: int | None
    input_tokens: int | None
    cached_input_tokens: int | None
    output_tokens: int | None
    total_tokens: int
    cost_usd: float | None
    cost_basis: str
    revision: int
    requests: int
    tool_count: int
    tool_errors: int
    recent_tools: tuple[tuple[str, str], ...]
    is_subagent: bool = False
    parent_id: str | None = None
    relationship_evidence: str | None = None
    request_times: tuple[int | None, ...] = ()
    context_used: int | None = None
    context_limit: int | None = None
    compactions: int = 0

    def to_dict(self) -> dict[str, Any]:
        # Remaining fields are immutable scalars or tuples of strings.
        payload = vars(self).copy()
        payload["status"] = self.status.to_dict()
        return payload


@dataclass(frozen=True)
class CanvasSourceSnapshot:
    key: str
    label: str
    sessions: int
    available: bool
    note: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class CanvasSnapshot:
    generated_at: str
    mode: str
    sessions: tuple[CanvasSessionSnapshot, ...]
    sources: tuple[CanvasSourceSnapshot, ...]
    coverage_note: str | None
    relationship_note: str
    limits: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "mode": self.mode,
            "sessions": [session.to_dict() for session in self.sessions],
            "sources": [source.to_dict() for source in self.sources],
            "coverage_note": self.coverage_note,
            "relationship_note": self.relationship_note,
            "limits": dict(self.limits),
        }


__all__ = [
    "CanvasSessionSnapshot",
    "CanvasSnapshot",
    "CanvasSourceSnapshot",
    "CanvasStatus",
    "_iso",
]
