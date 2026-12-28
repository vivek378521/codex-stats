from __future__ import annotations

from datetime import datetime

from ..models import SessionDetails
from ..repetition import REPEAT_THRESHOLD
from .models import CanvasStatus, _iso


def infer_canvas_status(
    detail: SessionDetails, *, activity_at: str | None, live_at: datetime | None = None
) -> CanvasStatus:
    """A saved report can attest to a turn outcome, never ongoing activity."""
    event = detail.last_turn_event
    if event == "session_ended":
        return CanvasStatus(
            state="done", reason=event, at=_iso(detail.last_turn_at), evidence={"type": "session", "event": event}
        )
    if live_at and event in ("user_message", "tool_result", "assistant_message"):
        return CanvasStatus(
            state="unknown", reason=event, at=_iso(detail.last_turn_at), evidence={"type": "message", "event": event}
        )
    if live_at and detail.last_turn_at and event in ("running", "input_requested"):
        age = (live_at - detail.last_turn_at).total_seconds()
        waiting = event == "input_requested"
        if 0 <= age < (86400 if waiting else 120):
            if not waiting and detail.consecutive_calls >= REPEAT_THRESHOLD:
                return CanvasStatus(
                    state="repeating",
                    reason="repeated_call",
                    at=_iso(detail.last_turn_at),
                    evidence={"type": "consecutive_calls", "count": detail.consecutive_calls},
                )
            return CanvasStatus(
                state="waiting" if waiting else "working",
                reason=event,
                at=_iso(detail.last_turn_at),
                evidence={"type": "turn_signal", "event": event},
            )
    if event in ("task_complete", "turn_completed", "turn_failed", "turn_aborted"):
        return CanvasStatus(
            state={"turn_failed": "failed", "turn_aborted": "unknown"}.get(event, "done"),
            reason=event,
            at=_iso(detail.last_turn_at),
            evidence={"type": "turn_signal", "event": event},
        )
    # A verification command can succeed in the middle of an unfinished task.
    return CanvasStatus(
        state="unknown",
        reason="no_turn_outcome" if event else "insufficient_evidence",
        at=_iso(detail.last_turn_at) if event and detail.last_turn_at else activity_at,
        evidence={"type": "none", "tool_calls": len(detail.tool_calls)},
    )
