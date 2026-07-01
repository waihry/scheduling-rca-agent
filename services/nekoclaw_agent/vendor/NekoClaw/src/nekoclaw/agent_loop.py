from __future__ import annotations

import asyncio
from dataclasses import dataclass
from time import time
from typing import Awaitable, Callable

from .context import prune_context_messages
from .events import MiniAgentResult, MiniAgentStream
from .message_convert import convert_messages_to_provider
from .models import ContentBlock, Message, ToolCall
from .provider import ModelInfo, Provider, StreamOptions
from .tools.base import Tool, ToolContext


@dataclass(slots=True)
class AgentLoopParams:
    run_id: str
    session_key: str
    agent_id: str
    current_messages: list[Message]
    compaction_summary: Message | None
    system_prompt: str
    tools_for_run: list[Tool]
    tool_ctx: ToolContext
    model: ModelInfo
    provider: Provider
    api_key: str | None
    temperature: float | None
    reasoning: str | None
    max_turns: int
    context_tokens: int
    append_message: Callable[[str, Message], Awaitable[None]]
    get_steering_messages: Callable[[], Awaitable[list[Message]]]
    get_follow_up_messages: Callable[[], Awaitable[list[Message]]] | None
    abort_event: asyncio.Event


def _skip_tool_call(call: ToolCall) -> ContentBlock:
    return ContentBlock(
        type="tool_result",
        tool_use_id=call.id,
        name=call.name,
        content="Skipped due to queued user message.",
    )


def run_agent_loop(params: AgentLoopParams) -> MiniAgentStream:
    stream = MiniAgentStream()

    async def _runner() -> None:
        turns = 0
        total_tool_calls = 0
        final_text = ""
        pending_messages = await params.get_steering_messages()

        try:
            outer_running = True
            while outer_running:
                has_more_tool_calls = True

                while has_more_tool_calls or pending_messages:
                    if turns >= params.max_turns or params.abort_event.is_set():
                        outer_running = False
                        break

                    turns += 1
                    stream.push({"type": "turn_start", "turn": turns})

                    if pending_messages:
                        for message in pending_messages:
                            await params.append_message(params.session_key, message)
                            params.current_messages.append(message)
                        pending_messages = []

                    prune_result = prune_context_messages(params.current_messages, params.context_tokens)
                    messages_for_model = prune_result.messages
                    if params.compaction_summary is not None:
                        messages_for_model = [params.compaction_summary, *messages_for_model]

                    context = {
                        "system_prompt": params.system_prompt,
                        "messages": convert_messages_to_provider(messages_for_model),
                        "tools": [
                            {
                                "name": tool.name,
                                "description": tool.description,
                                "parameters": tool.input_schema,
                            }
                            for tool in params.tools_for_run
                        ],
                    }

                    assistant_content: list[ContentBlock] = []
                    tool_calls: list[ToolCall] = []
                    turn_text_parts: list[str] = []

                    async for event in params.provider.stream(
                        params.model,
                        context,
                        StreamOptions(
                            max_tokens=params.model.max_tokens,
                            api_key=params.api_key,
                            temperature=params.temperature,
                            reasoning=params.reasoning,
                        ),
                    ):
                        event_type = event["type"]
                        if event_type == "thinking_delta":
                            stream.push({"type": "thinking_delta", "delta": event["delta"]})
                        elif event_type == "text_delta":
                            stream.push({"type": "message_delta", "delta": event["delta"]})
                        elif event_type == "text_end":
                            text = str(event["content"])
                            turn_text_parts.append(text)
                            assistant_content.append(ContentBlock(type="text", text=text))
                        elif event_type == "toolcall_end":
                            tool_call = ToolCall(
                                id=str(event["tool_call"]["id"]),
                                name=str(event["tool_call"]["name"]),
                                input=dict(event["tool_call"].get("arguments", {})),
                            )
                            assistant_content.append(
                                ContentBlock(
                                    type="tool_use",
                                    id=tool_call.id,
                                    name=tool_call.name,
                                    input=tool_call.input,
                                )
                            )
                            tool_calls.append(tool_call)
                        elif event_type == "error":
                            raise RuntimeError(str(event.get("error", "unknown stream error")))

                    assistant_message = Message(
                        role="assistant",
                        content=assistant_content,
                        timestamp=int(time() * 1000),
                    )
                    await params.append_message(params.session_key, assistant_message)
                    params.current_messages.append(assistant_message)

                    turn_text = "".join(turn_text_parts)
                    if turn_text:
                        stream.push({"type": "message_end", "message": assistant_message, "text": turn_text})

                    has_more_tool_calls = bool(tool_calls)
                    if not has_more_tool_calls:
                        final_text = turn_text
                        stream.push({"type": "turn_end", "turn": turns})
                        pending_messages = await params.get_steering_messages()
                        continue

                    tool_results: list[ContentBlock] = []
                    steering_messages: list[Message] | None = None

                    for idx, call in enumerate(tool_calls):
                        tool = next((item for item in params.tools_for_run if item.name == call.name), None)
                        stream.push(
                            {
                                "type": "tool_execution_start",
                                "tool_call_id": call.id,
                                "tool_name": call.name,
                                "args": call.input,
                            }
                        )

                        if tool is None:
                            result = f"未知工具: {call.name}"
                            is_error = True
                        else:
                            try:
                                result = await tool.execute(call.input, params.tool_ctx)
                                is_error = False
                            except Exception as exc:
                                result = f"执行错误: {exc}"
                                is_error = True

                        total_tool_calls += 1
                        stream.push(
                            {
                                "type": "tool_execution_end",
                                "tool_call_id": call.id,
                                "tool_name": call.name,
                                "result": result[:500],
                                "is_error": is_error,
                            }
                        )
                        tool_results.append(
                            ContentBlock(
                                type="tool_result",
                                tool_use_id=call.id,
                                name=call.name,
                                content=result,
                            )
                        )

                        steering = await params.get_steering_messages()
                        if steering:
                            steering_messages = steering
                            for skipped in tool_calls[idx + 1 :]:
                                stream.push(
                                    {
                                        "type": "tool_skipped",
                                        "tool_call_id": skipped.id,
                                        "tool_name": skipped.name,
                                    }
                                )
                                tool_results.append(_skip_tool_call(skipped))
                            stream.push({"type": "steering", "pending_count": len(steering)})
                            break

                    result_message = Message(
                        role="user",
                        content=tool_results,
                        timestamp=int(time() * 1000),
                    )
                    await params.append_message(params.session_key, result_message)
                    params.current_messages.append(result_message)
                    stream.push({"type": "turn_end", "turn": turns})
                    pending_messages = steering_messages or await params.get_steering_messages()

                if not outer_running:
                    break

                if params.get_follow_up_messages is not None:
                    follow_up = await params.get_follow_up_messages()
                    if follow_up:
                        pending_messages = follow_up
                        continue
                break

            stream.push({"type": "agent_end", "run_id": params.run_id, "messages": params.current_messages})
            stream.end(
                MiniAgentResult(
                    final_text=final_text,
                    turns=turns,
                    total_tool_calls=total_tool_calls,
                    messages=list(params.current_messages),
                )
            )
        except Exception as exc:
            stream.push({"type": "agent_error", "run_id": params.run_id, "error": str(exc)})
            stream.end(
                MiniAgentResult(
                    final_text=final_text,
                    turns=turns,
                    total_tool_calls=total_tool_calls,
                    messages=list(params.current_messages),
                )
            )

    asyncio.create_task(_runner())
    return stream
