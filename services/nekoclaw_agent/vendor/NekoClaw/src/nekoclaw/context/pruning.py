from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase

from ..models import ContentBlock, Message
from .tokens import CHARS_PER_TOKEN_ESTIMATE, estimate_message_chars, estimate_messages_chars

DEFAULT_CONTEXT_PRUNING_SETTINGS = {
    "max_history_share": 0.5,
    "keep_last_assistants": 3,
    "soft_trim_ratio": 0.3,
    "hard_clear_ratio": 0.5,
    "min_prunable_tool_chars": 50_000,
    "soft_trim": {
        "max_chars": 4_000,
        "head_chars": 1_500,
        "tail_chars": 1_500,
    },
    "hard_clear": {
        "enabled": True,
        "placeholder": "[Old tool result content cleared]",
    },
    "tools": {},
}


@dataclass(slots=True)
class PruneResult:
    messages: list[Message]
    dropped_messages: list[Message]
    trimmed_tool_results: int
    hard_cleared_tool_results: int
    total_chars: int
    kept_chars: int
    dropped_chars: int
    budget_chars: int


def resolve_pruning_settings(raw: dict | None = None) -> dict:
    resolved = {
        "max_history_share": DEFAULT_CONTEXT_PRUNING_SETTINGS["max_history_share"],
        "keep_last_assistants": DEFAULT_CONTEXT_PRUNING_SETTINGS["keep_last_assistants"],
        "soft_trim_ratio": DEFAULT_CONTEXT_PRUNING_SETTINGS["soft_trim_ratio"],
        "hard_clear_ratio": DEFAULT_CONTEXT_PRUNING_SETTINGS["hard_clear_ratio"],
        "min_prunable_tool_chars": DEFAULT_CONTEXT_PRUNING_SETTINGS["min_prunable_tool_chars"],
        "soft_trim": dict(DEFAULT_CONTEXT_PRUNING_SETTINGS["soft_trim"]),
        "hard_clear": dict(DEFAULT_CONTEXT_PRUNING_SETTINGS["hard_clear"]),
        "tools": dict(DEFAULT_CONTEXT_PRUNING_SETTINGS["tools"]),
    }
    if not raw:
        return resolved
    for key in ("max_history_share", "keep_last_assistants", "soft_trim_ratio", "hard_clear_ratio", "min_prunable_tool_chars"):
        if key in raw:
            resolved[key] = raw[key]
    if "soft_trim" in raw:
        resolved["soft_trim"].update(raw["soft_trim"])
    if "hard_clear" in raw:
        resolved["hard_clear"].update(raw["hard_clear"])
    if "tools" in raw:
        resolved["tools"] = raw["tools"]
    return resolved


def _clone_message(message: Message, content: str | list[ContentBlock]) -> Message:
    return Message(role=message.role, content=content, timestamp=message.timestamp)


def _make_tool_prunable_predicate(match: dict | None):
    if not match:
        return lambda _tool_name: True
    deny = [item.lower() for item in match.get("deny", [])]
    allow = [item.lower() for item in match.get("allow", [])]

    def _predicate(tool_name: str) -> bool:
        normalized = tool_name.strip().lower()
        if any(fnmatchcase(normalized, pattern) for pattern in deny):
            return False
        if not allow:
            return True
        return any(fnmatchcase(normalized, pattern) for pattern in allow)

    return _predicate


def _is_tool_result_protected(_block: ContentBlock) -> bool:
    return False


def _soft_trim_tool_result_block(block: ContentBlock, settings: dict, is_prunable) -> tuple[ContentBlock, bool]:
    if block.type != "tool_result":
        return block, False
    if _is_tool_result_protected(block):
        return block, False
    if block.name and not is_prunable(block.name):
        return block, False
    raw = block.content or ""
    raw_len = len(raw)
    if raw_len <= settings["max_chars"]:
        return block, False
    head_chars = max(0, int(settings["head_chars"]))
    tail_chars = max(0, int(settings["tail_chars"]))
    if head_chars + tail_chars >= raw_len:
        return block, False
    head = raw[:head_chars]
    tail = raw[-tail_chars:]
    trimmed_text = (
        f"{head}\n...\n{tail}\n\n"
        f"[Tool result trimmed: kept first {head_chars} chars and last {tail_chars} chars of {raw_len} chars.]"
    )
    return (
        ContentBlock(
            type=block.type,
            text=block.text,
            id=block.id,
            name=block.name,
            input=block.input,
            tool_use_id=block.tool_use_id,
            content=trimmed_text,
        ),
        True,
    )


def _apply_soft_trim(messages: list[Message], settings: dict, is_prunable) -> tuple[list[Message], int]:
    trimmed_count = 0
    output: list[Message] = []
    for message in messages:
        if isinstance(message.content, str):
            output.append(message)
            continue
        changed = False
        next_blocks: list[ContentBlock] = []
        for block in message.content:
            next_block, trimmed = _soft_trim_tool_result_block(block, settings["soft_trim"], is_prunable)
            if trimmed:
                trimmed_count += 1
                changed = True
            next_blocks.append(next_block)
        output.append(_clone_message(message, next_blocks) if changed else message)
    return output, trimmed_count


def _count_prunable_tool_chars(messages: list[Message], is_prunable) -> int:
    total = 0
    for message in messages:
        if isinstance(message.content, str):
            continue
        for block in message.content:
            if block.type != "tool_result":
                continue
            if _is_tool_result_protected(block):
                continue
            if block.name and not is_prunable(block.name):
                continue
            total += len(block.content or "")
    return total


def _apply_hard_clear(messages: list[Message], settings: dict, is_prunable, char_window: int) -> tuple[list[Message], int]:
    if not settings["hard_clear"]["enabled"]:
        return messages, 0
    total_chars = estimate_messages_chars(messages)
    if total_chars / char_window < settings["hard_clear_ratio"]:
        return messages, 0
    if _count_prunable_tool_chars(messages, is_prunable) < settings["min_prunable_tool_chars"]:
        return messages, 0

    cleared = 0
    output: list[Message] = []
    placeholder = settings["hard_clear"]["placeholder"]
    for message in messages:
        if isinstance(message.content, str):
            output.append(message)
            continue
        changed = False
        next_blocks: list[ContentBlock] = []
        for block in message.content:
            if (
                block.type == "tool_result"
                and not _is_tool_result_protected(block)
                and block.content
                and (not block.name or is_prunable(block.name))
                and total_chars / char_window >= settings["hard_clear_ratio"]
            ):
                before_len = len(block.content)
                next_blocks.append(
                    ContentBlock(
                        type=block.type,
                        text=block.text,
                        id=block.id,
                        name=block.name,
                        input=block.input,
                        tool_use_id=block.tool_use_id,
                        content=placeholder,
                    )
                )
                total_chars -= before_len - len(placeholder)
                cleared += 1
                changed = True
                continue
            next_blocks.append(block)
        output.append(_clone_message(message, next_blocks) if changed else message)
    return output, cleared


def _find_assistant_cutoff_index(messages: list[Message], keep_last_assistants: int) -> int | None:
    if keep_last_assistants <= 0:
        return len(messages)
    remaining = keep_last_assistants
    for index in range(len(messages) - 1, -1, -1):
        if messages[index].role != "assistant":
            continue
        remaining -= 1
        if remaining == 0:
            return index
    return None


def _slice_within_budget(messages: list[Message], budget_chars: int) -> list[Message]:
    kept: list[Message] = []
    used = 0
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        chars = estimate_message_chars(message)
        if used + chars > budget_chars and kept:
            break
        kept.append(message)
        used += chars
    kept.reverse()
    return kept


def prune_context_messages(messages: list[Message], context_window_tokens: int, settings: dict | None = None) -> PruneResult:
    resolved = resolve_pruning_settings(settings)
    context_tokens = max(1, int(context_window_tokens))
    char_window = context_tokens * CHARS_PER_TOKEN_ESTIMATE
    budget_chars = max(1, int(char_window * resolved["max_history_share"]))
    is_prunable = _make_tool_prunable_predicate(resolved["tools"])

    current = list(messages)
    trimmed_tool_results = 0
    hard_cleared_tool_results = 0

    if estimate_messages_chars(current) / char_window > resolved["soft_trim_ratio"]:
        current, trimmed_tool_results = _apply_soft_trim(current, resolved, is_prunable)
    if estimate_messages_chars(current) / char_window > resolved["hard_clear_ratio"]:
        current, hard_cleared_tool_results = _apply_hard_clear(current, resolved, is_prunable, char_window)

    after_clear_chars = estimate_messages_chars(current)
    if after_clear_chars <= budget_chars:
        return PruneResult(
            messages=current,
            dropped_messages=[],
            trimmed_tool_results=trimmed_tool_results,
            hard_cleared_tool_results=hard_cleared_tool_results,
            total_chars=after_clear_chars,
            kept_chars=after_clear_chars,
            dropped_chars=0,
            budget_chars=budget_chars,
        )

    cutoff_index = _find_assistant_cutoff_index(current, resolved["keep_last_assistants"])
    protected_index = cutoff_index if cutoff_index is not None else 0
    protected_messages = current[protected_index:]
    protected_chars = estimate_messages_chars(protected_messages)
    if protected_chars > budget_chars:
        kept = _slice_within_budget(current, budget_chars)
    else:
        kept = list(protected_messages)
        remaining = budget_chars - protected_chars
        for index in range(protected_index - 1, -1, -1):
            message = current[index]
            msg_chars = estimate_message_chars(message)
            if msg_chars > remaining:
                break
            kept.insert(0, message)
            remaining -= msg_chars

    kept_ids = {id(message) for message in kept}
    dropped_messages = [message for message in current if id(message) not in kept_ids]
    kept_chars = estimate_messages_chars(kept)
    return PruneResult(
        messages=kept,
        dropped_messages=dropped_messages,
        trimmed_tool_results=trimmed_tool_results,
        hard_cleared_tool_results=hard_cleared_tool_results,
        total_chars=after_clear_chars,
        kept_chars=kept_chars,
        dropped_chars=max(0, after_clear_chars - kept_chars),
        budget_chars=budget_chars,
    )
