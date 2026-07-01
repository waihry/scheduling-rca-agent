from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import time

from ..models import Message
from ..session import create_compaction_summary_message
from .pruning import PruneResult, prune_context_messages
from .tokens import estimate_message_tokens, estimate_messages_tokens

BASE_CHUNK_RATIO = 0.4
MIN_CHUNK_RATIO = 0.15
SAFETY_MARGIN = 1.2
DEFAULT_SUMMARY_MAX_TOKENS = 900
DEFAULT_CONTEXT_WINDOW_TOKENS = 200_000
DEFAULT_COMPACTION_SETTINGS = {
    "enabled": True,
    "reserve_tokens": 20_000,
    "keep_recent_tokens": 20_000,
}

SummarizeFn = Callable[[dict[str, object]], Awaitable[str]]


@dataclass(slots=True)
class CompactionResult:
    summary: str | None
    summary_message: Message | None
    prune_result: PruneResult


def compute_adaptive_chunk_ratio(messages: list[Message], context_window: int) -> float:
    if not messages:
        return BASE_CHUNK_RATIO
    total_tokens = estimate_messages_tokens(messages)
    avg_tokens = total_tokens / len(messages)
    safe_avg_tokens = avg_tokens * SAFETY_MARGIN
    avg_ratio = safe_avg_tokens / context_window
    if avg_ratio > 0.1:
        reduction = min(avg_ratio * 2, BASE_CHUNK_RATIO - MIN_CHUNK_RATIO)
        return max(MIN_CHUNK_RATIO, BASE_CHUNK_RATIO - reduction)
    return BASE_CHUNK_RATIO


def should_trigger_compaction(messages: list[Message], context_window_tokens: int, settings: dict | None = None) -> bool:
    resolved = dict(DEFAULT_COMPACTION_SETTINGS)
    if settings:
        resolved.update(settings)
    if not resolved["enabled"]:
        return False
    return estimate_messages_tokens(messages) > context_window_tokens - resolved["reserve_tokens"]


def _extract_user_text(content: Message["content"]) -> str:
    if isinstance(content, str):
        return content
    return "".join(block.text or "" for block in content if block.type == "text")


def _serialize_conversation(messages: list[Message]) -> str:
    parts: list[str] = []
    for message in messages:
        if message.role == "user":
            text = _extract_user_text(message.content)
            if text:
                parts.append(f"[User]: {text}")
            if isinstance(message.content, list):
                for block in message.content:
                    if block.type == "tool_result" and block.content:
                        parts.append(f"[Tool result]: {block.content}")
            continue
        if isinstance(message.content, str):
            parts.append(f"[Assistant]: {message.content}")
            continue
        text_parts: list[str] = []
        tool_calls: list[str] = []
        for block in message.content:
            if block.type == "text" and block.text:
                text_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append(f"{block.name or 'tool'}({block.input or {}})")
        if text_parts:
            parts.append(f"[Assistant]: {' '.join(text_parts)}")
        if tool_calls:
            parts.append(f"[Assistant tool calls]: {'; '.join(tool_calls)}")
    return "\n\n".join(parts)


async def build_compaction_summary(
    summarize: SummarizeFn,
    messages: list[Message],
    context_window_tokens: int,
    max_tokens: int | None = None,
    reserve_tokens: int | None = None,
    custom_instructions: str | None = None,
) -> str:
    if not messages:
        return "No prior history."
    resolved_reserve = reserve_tokens or DEFAULT_COMPACTION_SETTINGS["reserve_tokens"]
    resolved_max_tokens = max(64, int(max_tokens or (0.8 * resolved_reserve)))
    prompt = f"<conversation>\n{_serialize_conversation(messages)}\n</conversation>"
    if custom_instructions:
        prompt += f"\n\nAdditional focus: {custom_instructions}"
    return await summarize(
        {
            "system": "你是上下文摘要助手。不要继续对话，只输出结构化摘要。",
            "user_prompt": prompt,
            "max_tokens": resolved_max_tokens,
            "context_window_tokens": context_window_tokens,
        }
    )


async def compact_history_if_needed(
    summarize: SummarizeFn,
    messages: list[Message],
    context_window_tokens: int,
    pruning_settings: dict | None = None,
    compaction_settings: dict | None = None,
    max_tokens: int | None = None,
) -> CompactionResult:
    prune_result = prune_context_messages(messages, context_window_tokens, pruning_settings)
    if not should_trigger_compaction(messages, context_window_tokens, compaction_settings):
        return CompactionResult(summary=None, summary_message=None, prune_result=prune_result)
    if not prune_result.dropped_messages:
        return CompactionResult(summary=None, summary_message=None, prune_result=prune_result)
    resolved_settings = dict(DEFAULT_COMPACTION_SETTINGS)
    if compaction_settings:
        resolved_settings.update(compaction_settings)
    summary = await build_compaction_summary(
        summarize=summarize,
        messages=prune_result.dropped_messages,
        context_window_tokens=context_window_tokens,
        max_tokens=max_tokens,
        reserve_tokens=resolved_settings["reserve_tokens"],
    )
    summary_message = create_compaction_summary_message(summary, int(time() * 1000))
    return CompactionResult(summary=summary, summary_message=summary_message, prune_result=prune_result)
