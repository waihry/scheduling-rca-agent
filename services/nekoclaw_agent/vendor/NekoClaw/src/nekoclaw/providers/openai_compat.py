from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from threading import Thread
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from ..provider import ModelInfo, ProviderEvent, StreamOptions


def _json_headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def _normalize_user_content(content: Any) -> Any:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        text_parts: list[dict[str, str]] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text")
                if isinstance(text, str) and text:
                    text_parts.append({"type": "text", "text": text})
        return text_parts or ""
    return str(content)


def _normalize_assistant_message(message: dict[str, Any]) -> dict[str, Any]:
    raw_content = message.get("content")
    content_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []

    if isinstance(raw_content, list):
        for item in raw_content:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text" and isinstance(item.get("text"), str):
                content_parts.append(item["text"])
            elif item.get("type") == "tool_call":
                tool_calls.append(
                    {
                        "id": str(item.get("id") or ""),
                        "type": "function",
                        "function": {
                            "name": str(item.get("name") or ""),
                            "arguments": json.dumps(item.get("arguments") or {}, ensure_ascii=False),
                        },
                    }
                )
    elif isinstance(raw_content, str):
        content_parts.append(raw_content)

    payload: dict[str, Any] = {
        "role": "assistant",
        "content": "\n".join(part for part in content_parts if part) or None,
    }
    if tool_calls:
        payload["tool_calls"] = tool_calls
    return payload


def _drop_incomplete_tool_call_tail(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """OpenAI-compatible APIs reject assistant tool_calls not followed by tool results.

    Some providers or interrupted runs can leave an incomplete tail in persisted history.
    Drop only that tail before sending the next request.
    """
    cleaned: list[dict[str, Any]] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        if message.get("role") != "assistant":
            cleaned.append(message)
            index += 1
            continue

        normalized = _normalize_assistant_message(message)
        tool_calls = normalized.get("tool_calls")
        if not isinstance(tool_calls, list) or not tool_calls:
            cleaned.append(message)
            index += 1
            continue

        required_ids = [str(call.get("id") or "") for call in tool_calls]
        cursor = index + 1
        matched_ids: list[str] = []
        while cursor < len(messages) and messages[cursor].get("role") == "tool":
            matched_ids.append(str(messages[cursor].get("tool_call_id") or ""))
            cursor += 1

        if matched_ids[: len(required_ids)] != required_ids:
            break

        cleaned.append(message)
        cleaned.extend(messages[index + 1 : index + 1 + len(required_ids)])
        index = index + 1 + len(required_ids)
    return cleaned


def _convert_messages_to_openai(system_prompt: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for message in _drop_incomplete_tool_call_tail(messages):
        role = message.get("role")
        if role == "assistant":
            payload.append(_normalize_assistant_message(message))
        elif role == "tool":
            payload.append(
                {
                    "role": "tool",
                    "tool_call_id": str(message.get("tool_call_id") or ""),
                    "content": str(message.get("content") or ""),
                }
            )
        elif role == "user":
            payload.append({"role": "user", "content": _normalize_user_content(message.get("content"))})
    return payload


def _parse_tool_arguments(raw_arguments: Any) -> dict[str, Any]:
    if isinstance(raw_arguments, dict):
        return raw_arguments
    if isinstance(raw_arguments, str) and raw_arguments.strip():
        try:
            parsed = json.loads(raw_arguments)
        except json.JSONDecodeError:
            return {"raw": raw_arguments}
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    return {}


def _build_payload(model: ModelInfo, context: dict[str, Any], options: StreamOptions) -> dict[str, Any]:
    tools = context.get("tools") if isinstance(context.get("tools"), list) else []
    payload: dict[str, Any] = {
        "model": model.id,
        "messages": _convert_messages_to_openai(str(context.get("system_prompt") or ""), list(context.get("messages") or [])),
        "stream": True,
    }
    if tools:
        payload["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": str(tool.get("name") or ""),
                    "description": str(tool.get("description") or ""),
                    "parameters": tool.get("parameters") or {"type": "object", "properties": {}},
                },
            }
            for tool in tools
        ]
        payload["tool_choice"] = "auto"
    if options.max_tokens:
        payload["max_tokens"] = options.max_tokens
    if options.temperature is not None:
        payload["temperature"] = options.temperature
    normalized_reasoning = (options.reasoning or "").strip().lower()
    if normalized_reasoning and normalized_reasoning != "none":
        payload["enable_thinking"] = True
    elif normalized_reasoning == "none":
        payload["enable_thinking"] = False
    return payload


def _open_request(url: str, api_key: str, payload: dict[str, Any], timeout: float):
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=_json_headers(api_key),
        method="POST",
    )
    return urlopen(request, timeout=timeout)


def _iter_sse_events(url: str, api_key: str, payload: dict[str, Any], timeout: float):
    try:
        with _open_request(url, api_key, payload, timeout) as response:
            for raw_line in response:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data:
                    continue
                if data == "[DONE]":
                    break
                try:
                    parsed = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    yield parsed
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = None
        detail = parsed.get("error", {}).get("message") if isinstance(parsed, dict) else body
        raise RuntimeError(f"provider http {exc.code}: {detail or exc.reason}") from exc
    except URLError as exc:
        raise RuntimeError(f"provider connection error: {exc.reason}") from exc


@dataclass(slots=True)
class _ToolCallState:
    tool_id: str = ""
    name: str = ""
    arguments_parts: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.arguments_parts is None:
            self.arguments_parts = []


def _apply_delta_to_tool_calls(states: dict[int, _ToolCallState], delta_tool_calls: list[Any]) -> None:
    for item in delta_tool_calls:
        if not isinstance(item, dict):
            continue
        index = int(item.get("index") or 0)
        state = states.setdefault(index, _ToolCallState())
        if item.get("id"):
            state.tool_id = str(item["id"])
        function = item.get("function") if isinstance(item.get("function"), dict) else {}
        name_part = function.get("name")
        if isinstance(name_part, str) and name_part:
            state.name += name_part
        args_part = function.get("arguments")
        if isinstance(args_part, str) and args_part:
            state.arguments_parts.append(args_part)


async def _iter_stream_queue(url: str, api_key: str, payload: dict[str, Any], timeout: float):
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[object] = asyncio.Queue()
    sentinel = object()

    def _producer() -> None:
        try:
            for event in _iter_sse_events(url, api_key, payload, timeout):
                loop.call_soon_threadsafe(queue.put_nowait, event)
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, exc)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, sentinel)

    thread = Thread(target=_producer, daemon=True)
    thread.start()

    while True:
        item = await queue.get()
        if item is sentinel:
            break
        if isinstance(item, Exception):
            raise item
        yield item


@dataclass(slots=True)
class OpenAICompatProvider:
    api_key: str
    base_url: str = "https://api.openai.com/v1"
    timeout: float = 120.0

    async def stream(
        self,
        model: ModelInfo,
        context: dict[str, Any],
        options: StreamOptions,
    ):
        url = f"{self.base_url.rstrip('/')}/chat/completions"
        payload = _build_payload(model, context, options)
        text_parts: list[str] = []
        tool_call_states: dict[int, _ToolCallState] = {}

        async for response in _iter_stream_queue(url, self.api_key, payload, self.timeout):
            choices = response.get("choices")
            if not isinstance(choices, list) or not choices:
                continue
            choice = choices[0] if isinstance(choices[0], dict) else {}
            delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}

            reasoning_delta = delta.get("reasoning_content")
            if isinstance(reasoning_delta, str) and reasoning_delta:
                yield {"type": "thinking_delta", "delta": reasoning_delta}

            content_delta = delta.get("content")
            if isinstance(content_delta, str) and content_delta:
                text_parts.append(content_delta)
                yield {"type": "text_delta", "delta": content_delta}

            delta_tool_calls = delta.get("tool_calls")
            if isinstance(delta_tool_calls, list):
                _apply_delta_to_tool_calls(tool_call_states, delta_tool_calls)

            finish_reason = choice.get("finish_reason")
            if finish_reason in {"stop", "length"}:
                final_text = "".join(text_parts)
                if final_text:
                    yield {"type": "text_end", "content": final_text}
                return
            if finish_reason == "tool_calls":
                final_text = "".join(text_parts)
                if final_text:
                    yield {"type": "text_end", "content": final_text}
                for index in sorted(tool_call_states):
                    state = tool_call_states[index]
                    tool_id = state.tool_id or f"call_{index}"
                    yield {
                        "type": "toolcall_end",
                        "tool_call": {
                            "id": tool_id,
                            "name": state.name,
                            "arguments": _parse_tool_arguments("".join(state.arguments_parts)),
                        },
                    }
                return

        final_text = "".join(text_parts)
        if final_text:
            yield {"type": "text_end", "content": final_text}
        for index in sorted(tool_call_states):
            state = tool_call_states[index]
            tool_id = state.tool_id or f"call_{index}"
            yield {
                "type": "toolcall_end",
                "tool_call": {
                    "id": tool_id,
                    "name": state.name,
                    "arguments": _parse_tool_arguments("".join(state.arguments_parts)),
                },
            }
