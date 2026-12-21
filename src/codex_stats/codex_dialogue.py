"""Read visible Codex dialogue across legacy, completed-item and response formats."""

from __future__ import annotations

from typing import Any

from .models import _TITLE_NOISE_PREFIXES


class CodexDialogue:
    """Coalesce adjacent representations while keeping intentional repeated messages."""

    def __init__(self) -> None:
        self.previous: tuple[str, int] | None = None
        self.formats: set[str] = set()

    def read(self, kind: object, data: dict[str, Any]) -> tuple[str, str] | None:
        event = data.get("type")
        if event in ("task_started", "turn_started"):
            self.previous = None
        if kind == "event_msg" and event in ("user_message", "agent_message"):
            source = "legacy"
            role = "user" if event == "user_message" else "assistant"
            content = data.get("message")
        elif kind == "event_msg" and event == "item_completed":
            item = data.get("item")
            if not isinstance(item, dict) or item.get("type") not in ("UserMessage", "AgentMessage"):
                return None
            source = "item"
            role = "user" if item["type"] == "UserMessage" else "assistant"
            content = item.get("content")
            data = item
        elif kind == "response_item" and event == "message" and data.get("role") in ("user", "assistant"):
            source = "response"
            role = data["role"]
            content = data.get("content")
        else:
            return None

        if role == "assistant" and data.get("phase") not in (None, "commentary", "final_answer"):
            return None

        def visible(text: str) -> bool:
            return role != "user" or not text.lstrip().startswith(
                (
                    *_TITLE_NOISE_PREFIXES,
                    "<turn_aborted",
                    "<subagent_notification",
                    "<collaboration_mode",
                    "<developer_instructions",
                    "# AGENTS.md instructions for ",
                )
            )

        if isinstance(content, list):
            allowed = ("text", "Text", "input_text" if role == "user" else "output_text")
            content = "\n".join(
                block["text"]
                for block in content
                if isinstance(block, dict)
                and block.get("type") in allowed
                and isinstance(block.get("text"), str)
                and visible(block["text"])
            )
        if not isinstance(content, str) or not (text := content.strip()) or not visible(text):
            return None
        # Live monitoring retains no message body. New copies of the same
        # format are separate messages even when their text is identical.
        key = (role, hash(text))
        if key == self.previous and source not in self.formats:
            self.formats.add(source)
            return None
        self.previous = key
        self.formats = {source}
        return role, text
