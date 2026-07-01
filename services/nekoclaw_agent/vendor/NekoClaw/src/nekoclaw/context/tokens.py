from __future__ import annotations

import json

from ..models import ContentBlock, Message

CHARS_PER_TOKEN_ESTIMATE = 4


def estimate_block_chars(block: ContentBlock) -> int:
    if block.type == "text":
        return len(block.text or "")
    if block.type == "tool_use":
        base = len(block.name or "")
        try:
            input_data = json.dumps(block.input or {}, ensure_ascii=False)
            return base + len(input_data) + 16
        except Exception:
            return base + 128
    if block.type == "tool_result":
        return len(block.content or "")
    return 0


def estimate_message_chars(message: Message) -> int:
    if isinstance(message.content, str):
        return len(message.content)
    return sum(estimate_block_chars(block) for block in message.content)


def estimate_messages_chars(messages: list[Message]) -> int:
    return sum(estimate_message_chars(message) for message in messages)


def estimate_message_tokens(message: Message) -> int:
    return max(1, (estimate_message_chars(message) + CHARS_PER_TOKEN_ESTIMATE - 1) // CHARS_PER_TOKEN_ESTIMATE)


def estimate_messages_tokens(messages: list[Message]) -> int:
    return sum(estimate_message_tokens(message) for message in messages)
