from __future__ import annotations

import os
from collections import Counter
from collections.abc import Iterator
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from ..config import PricingConfig
from ..ingest import ENV_MAX_SESSIONS
from ..metrics import _project_labels, estimate_detail_cost
from ..models import SessionDetails, SourceHealth
from ..sources import source_label
from .models import (
    CanvasSessionSnapshot,
    CanvasSnapshot,
    CanvasSourceSnapshot,
    _iso,
)
from .status import infer_canvas_status


def _short_id(value: str) -> str:
    cleaned = "".join(character for character in value if character.isalnum())[-6:]
    return cleaned or "session"


def _latest_action(detail: SessionDetails) -> str:
    if not detail.tool_calls:
        return "Not recorded"
    call = detail.tool_calls[-1]
    return call.name.replace("_", " ").strip()[:48] or "Not recorded"


def _project_name(detail: SessionDetails, labels: dict[str, str]) -> str:
    key = detail.session.project_key
    if not key:
        return "Ungrouped"
    return labels.get(key) or detail.session.project_name or Path(key).name or key


def _detail_time(detail: SessionDetails) -> datetime | None:
    candidates = [detail.session.updated_at, detail.started_at, detail.session.created_at, detail.last_turn_at]
    usable = [value for value in candidates if isinstance(value, datetime)]
    if not usable:
        return None
    return max(usable)


def _cost(detail: SessionDetails, pricing: PricingConfig | None) -> tuple[float | None, str]:
    recorded = detail.recorded_cost_usd
    if recorded is not None and recorded > 0:
        return recorded, "recorded"
    if pricing is None or (detail.effective_total_tokens() and not detail.token_split().total):
        return None, "unknown"
    return estimate_detail_cost(detail, pricing), "estimated"


def _title(detail: SessionDetails, parent_id: str | None) -> str:
    raw = (detail.title or "").strip()
    if raw:
        return raw[:120]
    source = detail.session.source
    kind = "subagent" if parent_id else "session"
    return f"{source_label(source)} {kind} {_short_id(detail.session.session_id)}"


def _session_snapshot(
    detail: SessionDetails,
    *,
    project_name: str,
    pricing: PricingConfig | None,
    session_id: str,
    parent_id: str | None,
    live_at: datetime | None = None,
) -> CanvasSessionSnapshot:
    split = detail.token_split()
    cost_usd, cost_basis = _cost(detail, pricing)
    activity = _detail_time(detail)
    started = detail.started_at or detail.session.created_at
    duration: int | None = None
    if started and activity and activity >= started:
        duration = max(0, int((activity - started).total_seconds()))
    status = infer_canvas_status(detail, activity_at=_iso(activity), live_at=live_at)
    source = detail.session.source
    project = detail.session.project_key or f"unassigned:{source}"
    return CanvasSessionSnapshot(
        id=session_id,
        source=source,
        source_label=source_label(source),
        project_key=sha256(project.encode("utf-8", "surrogatepass")).hexdigest()[:24],
        project_name=project_name,
        title="Guardian review" if detail.guardian_review else _title(detail, parent_id),
        agent_name=source_label(source),
        status=status,
        model=detail.session.model,
        latest_action=_latest_action(detail),
        created_at=_iso(detail.session.created_at),
        updated_at=_iso(activity),
        ended_at=status.at if status.reason == "session_ended" else None,
        duration_seconds=duration,
        context_used=detail.context_used,
        context_limit=detail.context_limit,
        compactions=len(detail.compaction_events),
        input_tokens=split.input_total if detail.input_tokens is not None else None,
        cached_input_tokens=detail.cached_input_tokens,
        output_tokens=split.output if detail.output_tokens is not None else None,
        total_tokens=detail.effective_total_tokens(),
        cost_usd=round(cost_usd, 4) if cost_usd is not None else None,
        cost_basis=cost_basis,
        revision=1,
        requests=detail.request_count,
        request_times=detail.request_times,
        tool_count=len(detail.tool_calls),
        tool_errors=sum(call.is_error for call in detail.tool_calls),
        recent_tools=tuple((call.name[:48], call.status) for call in detail.tool_calls[-100:]),
        is_subagent=bool(parent_id) or detail.guardian_review,
        parent_id=parent_id,
        relationship_evidence={
            "codex": "guardian_review" if detail.guardian_review else "thread_spawn",
            "claude": "subagents_directory",
            "opencode": "parent_id",
        }.get(source)
        if parent_id
        else None,
    )


def _parent_links(details: list[SessionDetails]) -> dict[str, str]:
    """Reject ambiguous identities and cycles, retaining missing parent references."""
    ids = Counter(f"{item.session.source}:{item.session.session_id}" for item in details)
    links = {}
    for item in details:
        child = f"{item.session.source}:{item.session.session_id}"
        parent = f"{item.session.source}:{item.parent_session_id}"
        if item.parent_session_id and ids[child] == 1 and ids[parent] <= 1:
            links[child] = parent
    visited: set[str] = set()
    for child in list(links):
        path: set[str] = set()
        while child in links and child not in visited:
            if child in path:
                while child in links:
                    child = links.pop(child)
                break
            path.add(child)
            child = links[child]
        visited.update(path)
    return links


def session_entries(details: list[SessionDetails]) -> Iterator[tuple[SessionDetails, str, str, str | None]]:
    """Resolve identities against the full set, including ambiguous parents and project names."""
    labels = _project_labels(details)
    parents = _parent_links(details)
    seen: dict[str, int] = {}
    for detail in details:
        base_id = f"{detail.session.source}:{detail.session.session_id}"
        count = seen.get(base_id, 0) + 1
        seen[base_id] = count
        session_id = base_id if count == 1 else f"{base_id}:{count}"
        yield detail, session_id, _project_name(detail, labels), parents.get(base_id)


def build_canvas_snapshot(
    details: list[SessionDetails],
    *,
    generated_at: datetime,
    pricing: PricingConfig | None = None,
    source_health: list[SourceHealth] | None = None,
    coverage_note: str | None = None,
    mode: str = "snapshot",
) -> CanvasSnapshot:
    sessions = [
        _session_snapshot(
            detail, project_name=project, pricing=pricing, session_id=session_id,
            parent_id=parent, live_at=generated_at if mode == "live" else None,
        )
        for detail, session_id, project, parent in session_entries(details)
    ]
    sessions.sort(key=lambda session: (session.updated_at or "", session.id), reverse=True)
    sources = tuple(
        CanvasSourceSnapshot(
            key=item.key,
            label=item.label,
            sessions=item.sessions,
            available=item.available,
            note=item.note,
            error="Source unavailable" if item.error else None,
        )
        for item in (source_health or [])
    )
    max_sessions = os.environ.get(ENV_MAX_SESSIONS, "2000")
    return CanvasSnapshot(
        generated_at=_iso(generated_at) or "",
        mode=mode,
        sessions=tuple(sessions),
        sources=sources,
        coverage_note=coverage_note,
        relationship_note="Only explicit parent references are shown.",
        limits={
            "snapshot_only": mode == "snapshot",
            "inspector": "summary",
            "history_cap": max_sessions,
        },
    )


def empty_canvas_snapshot(*, generated_at: datetime, mode: str = "snapshot") -> CanvasSnapshot:
    return CanvasSnapshot(
        generated_at=_iso(generated_at) or "",
        mode=mode,
        sessions=(),
        sources=(),
        coverage_note=None,
        relationship_note="No sessions were indexed.",
        limits={"snapshot_only": True, "inspector": "summary"},
    )
