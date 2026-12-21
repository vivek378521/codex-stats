"""Steer only a turn already running on the local Codex daemon."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from websockets.exceptions import WebSocketException
from websockets.sync.client import unix_connect


def control(home: Path, thread: str, expected: str | None = None, text: str = "") -> dict[str, Any]:
    if expected is not None and (not expected or not text.strip() or len(text) > 16000):
        raise ValueError("Enter an instruction of up to 16,000 characters.")
    path = home / "app-server-control" / "app-server-control.sock"
    try:
        with unix_connect(str(path), open_timeout=2, close_timeout=0.4, max_size=8 * 1024 * 1024) as socket:
            return _request(socket, thread, expected, text)
    except (WebSocketException, OSError, TimeoutError) as exc:
        raise ValueError("Codex is unavailable. Check the conversation before retrying.") from exc


def _request(socket: Any, thread: str, expected: str | None, text: str) -> dict[str, Any]:
    sequence = 0
    deadline = time.monotonic() + 4

    def rpc(method: str, params: dict[str, Any], *, notify: bool = False) -> Any:
        nonlocal sequence
        sequence += 1
        payload: dict[str, Any] = dict(method=method, params=params)
        if not notify:
            payload["id"] = sequence
        socket.send(json.dumps(payload))
        if notify:
            return None
        while time.monotonic() < deadline:
            response = json.loads(socket.recv(timeout=max(0, deadline - time.monotonic())))
            if response.get("id") == sequence and "method" not in response:
                if "error" in response:
                    raise ValueError("Codex declined the request. Check the current turn.")
                return response["result"]
        raise TimeoutError

    rpc("initialize", {"clientInfo": {"name": "agent_canvas", "version": "1.0"}})
    rpc("initialized", {}, notify=True)
    loaded = rpc("thread/loaded/list", {})
    if thread not in loaded["data"]:
        if expected is not None:
            raise ValueError("The thread is no longer connected.")
        return {"state": "external"}
    status = rpc("thread/read", {"threadId": thread, "includeTurns": False})["thread"]["status"]
    if status["type"] != "active":
        if expected is not None:
            raise ValueError("The turn has ended. Nothing was sent.")
        return {"state": status["type"]}
    turns = rpc("thread/turns/list", {"threadId": thread, "limit": 1, "itemsView": "notLoaded"})["data"]
    if not turns or turns[0]["status"] != "inProgress":
        raise ValueError("No active turn confirmed.")
    turn = turns[0]["id"]
    if expected is None:
        return {"state": "active", "turn": turn}
    if turn != expected:
        raise ValueError("The turn changed. Nothing was sent.")
    accepted = rpc(
        "turn/steer",
        {
            "threadId": thread,
            "expectedTurnId": turn,
            "input": [{"type": "text", "text": text, "text_elements": []}],
        },
    )
    if accepted.get("turnId") != turn:
        raise ValueError("Delivery unconfirmed. Check the conversation before retrying.")
    return {"state": "accepted"}
