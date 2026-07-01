from __future__ import annotations

from typing import Any

from .models import Message


def convert_messages_to_provider(messages: list[Message]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for message in messages:
        if message.role == "user":
            if isinstance(message.content, str):
                result.append({"role": "user", "content": message.content, "timestamp": message.timestamp})
                continue

            text_parts: list[dict[str, str]] = []
            for block in message.content:
                if block.type == "text" and block.text:
                    text_parts.append({"type": "text", "text": block.text})
                elif block.type == "tool_result":
                    result.append(
                        {
                            "role": "tool",
                            "tool_call_id": block.tool_use_id or "",
                            "name": block.name or "",
                            "content": block.content or "",
                            "timestamp": message.timestamp,
                        }
                    )
            if text_parts:
                result.append({"role": "user", "content": text_parts, "timestamp": message.timestamp})
            continue

        if isinstance(message.content, str):
            result.append({"role": "assistant", "content": [{"type": "text", "text": message.content}]})
            continue

        assistant_content: list[dict[str, Any]] = []
        for block in message.content:
            if block.type == "text" and block.text:
                assistant_content.append({"type": "text", "text": block.text})
            elif block.type == "tool_use":
                assistant_content.append(
                    {
                        "type": "tool_call",
                        "id": block.id or "",
                        "name": block.name or "",
                        "arguments": block.input or {},
                    }
                )
        result.append({"role": "assistant", "content": assistant_content})
    return result
