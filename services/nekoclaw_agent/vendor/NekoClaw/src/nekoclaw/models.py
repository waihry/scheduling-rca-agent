from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


MessageRole = Literal["user", "assistant"]
ContentType = Literal["text", "tool_use", "tool_result"]


@dataclass(slots=True)
class ContentBlock:
    type: ContentType
    text: str | None = None
    id: str | None = None
    name: str | None = None
    input: dict[str, Any] | None = None
    tool_use_id: str | None = None
    content: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"type": self.type}
        if self.text is not None:
            data["text"] = self.text
        if self.id is not None:
            data["id"] = self.id
        if self.name is not None:
            data["name"] = self.name
        if self.input is not None:
            data["input"] = self.input
        if self.tool_use_id is not None:
            data["tool_use_id"] = self.tool_use_id
        if self.content is not None:
            data["content"] = self.content
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ContentBlock":
        return cls(
            type=data["type"],
            text=data.get("text"),
            id=data.get("id"),
            name=data.get("name"),
            input=data.get("input"),
            tool_use_id=data.get("tool_use_id"),
            content=data.get("content"),
        )


@dataclass(slots=True)
class Message:
    role: MessageRole
    content: str | list[ContentBlock]
    timestamp: int

    def to_dict(self) -> dict[str, Any]:
        content: Any
        if isinstance(self.content, str):
            content = self.content
        else:
            content = [block.to_dict() for block in self.content]
        return {
            "role": self.role,
            "content": content,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Message":
        raw_content = data["content"]
        if isinstance(raw_content, list):
            content = [ContentBlock.from_dict(item) for item in raw_content]
        else:
            content = raw_content
        return cls(
            role=data["role"],
            content=content,
            timestamp=int(data["timestamp"]),
        )


@dataclass(slots=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RunResult:
    run_id: str
    text: str
    turns: int
    tool_calls: int
    memories_used: int = 0
