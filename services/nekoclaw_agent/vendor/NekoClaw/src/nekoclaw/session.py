from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote
from uuid import uuid4

from .models import ContentBlock, Message
from .paths import get_data_home

CURRENT_SESSION_VERSION = 1
COMPACTION_SUMMARY_PREFIX = (
    "The conversation history before this point was compacted into the following summary:\n\n<summary>\n"
)
COMPACTION_SUMMARY_SUFFIX = "\n</summary>"


def create_compaction_summary_message(summary: str, timestamp: int | None = None) -> Message:
    return Message(
        role="user",
        content=f"{COMPACTION_SUMMARY_PREFIX}{summary}{COMPACTION_SUMMARY_SUFFIX}",
        timestamp=timestamp or 0,
    )


@dataclass(slots=True)
class SessionState:
    file_path: Path
    header: dict[str, Any]
    messages: list[Message] = field(default_factory=list)
    flushed: bool = False
    has_assistant: bool = False


class SessionManager:
    def __init__(self, base_dir: str | Path | None = None) -> None:
        if base_dir is None:
            base_dir = get_data_home() / "sessions"
        self.base_dir = Path(base_dir)
        self._states: dict[str, SessionState] = {}

    def _session_path(self, session_key: str) -> Path:
        return self.base_dir / f"{quote(session_key, safe='')}.jsonl"

    def _create_header(self) -> dict[str, Any]:
        return {
            "type": "session",
            "version": CURRENT_SESSION_VERSION,
            "id": str(uuid4()),
        }

    async def load(self, session_key: str) -> list[Message]:
        state = self._ensure_state(session_key)
        return list(state.messages)

    async def append(self, session_key: str, message: Message) -> None:
        state = self._ensure_state(session_key)
        state.messages.append(message)
        if message.role == "assistant":
            state.has_assistant = True
        self._persist_if_needed(state, message)

    def get(self, session_key: str) -> list[Message]:
        state = self._states.get(session_key)
        return list(state.messages) if state else []

    async def clear(self, session_key: str) -> None:
        self._states.pop(session_key, None)
        path = self._session_path(session_key)
        if path.exists():
            path.unlink()

    async def list(self) -> list[str]:
        if not self.base_dir.exists():
            return []
        result: list[str] = []
        for file_path in sorted(self.base_dir.glob("*.jsonl")):
            result.append(unquote(file_path.stem))
        return result

    def _ensure_state(self, session_key: str) -> SessionState:
        cached = self._states.get(session_key)
        if cached:
            return cached

        file_path = self._session_path(session_key)
        state = SessionState(file_path=file_path, header=self._create_header())
        if file_path.exists():
            lines = [line for line in file_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            parsed = [json.loads(line) for line in lines]
            if parsed and isinstance(parsed[0], dict) and parsed[0].get("type") == "session":
                state.header = parsed[0]
                raw_messages = [item["message"] for item in parsed[1:] if item.get("type") == "message"]
            else:
                raw_messages = parsed
            state.messages = [Message.from_dict(item) for item in raw_messages]
            state.has_assistant = any(message.role == "assistant" for message in state.messages)
            state.flushed = state.has_assistant
        self._states[session_key] = state
        return state

    def _persist_if_needed(self, state: SessionState, message: Message) -> None:
        if not state.has_assistant:
            return
        state.file_path.parent.mkdir(parents=True, exist_ok=True)
        if not state.flushed:
            payload = [json.dumps(state.header, ensure_ascii=False)]
            for item in state.messages:
                payload.append(
                    json.dumps(
                        {"type": "message", "id": str(uuid4())[:8], "message": item.to_dict()},
                        ensure_ascii=False,
                    )
                )
            state.file_path.write_text("\n".join(payload) + "\n", encoding="utf-8")
            state.flushed = True
            return
        with state.file_path.open("a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {"type": "message", "id": str(uuid4())[:8], "message": message.to_dict()},
                    ensure_ascii=False,
                )
            )
            fh.write("\n")


__all__ = [
    "COMPACTION_SUMMARY_PREFIX",
    "COMPACTION_SUMMARY_SUFFIX",
    "ContentBlock",
    "Message",
    "SessionManager",
    "create_compaction_summary_message",
]
