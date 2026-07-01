from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from nekoclaw.agent import Agent, AgentConfig
from nekoclaw.models import Message
from nekoclaw.provider import ModelInfo, ProviderEvent, StreamOptions
from nekoclaw.tools import FunctionTool, ToolContext


class ScriptedProvider:
    def __init__(self, turns: list[list[ProviderEvent]]) -> None:
        self.turns = turns
        self.calls = 0

    async def stream(
        self,
        model: ModelInfo,
        context: dict[str, object],
        options: StreamOptions,
    ) -> AsyncIterator[ProviderEvent]:
        current = self.turns[self.calls]
        self.calls += 1
        for event in current:
            yield event


@pytest.mark.asyncio
async def test_agent_emits_core_events_and_persists_history(tmp_path: Path) -> None:
    provider = ScriptedProvider(
        turns=[
            [
                {"type": "text_delta", "delta": "hel"},
                {"type": "text_end", "content": "hello"},
            ]
        ]
    )
    agent = Agent(
        AgentConfig(
            provider=provider,
            model=ModelInfo(id="fake-model", provider="test"),
            session_dir=tmp_path / "sessions",
            workspace_dir=tmp_path,
        )
    )
    events: list[str] = []
    agent.subscribe(lambda event: events.append(event["type"]))

    result = await agent.run("demo", "hi")

    assert result.text == "hello"
    assert result.turns == 1
    assert events == ["agent_start", "turn_start", "message_delta", "message_end", "turn_end", "agent_end"]
    history = agent.get_history("demo")
    assert len(history) == 2
    assert history[0].role == "user"
    assert history[1].role == "assistant"


@pytest.mark.asyncio
async def test_agent_executes_tool_calls(tmp_path: Path) -> None:
    async def echo_tool(input_data: dict[str, object], ctx: ToolContext) -> str:
        return f"echo:{input_data['text']}"

    tool = FunctionTool(
        name="echo",
        description="Echoes text",
        input_schema={
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
        execute_fn=echo_tool,
    )

    provider = ScriptedProvider(
        turns=[
            [
                {
                    "type": "toolcall_end",
                    "tool_call": {"id": "call_1", "name": "echo", "arguments": {"text": "pong"}},
                }
            ],
            [{"type": "text_end", "content": "done"}],
        ]
    )
    agent = Agent(
        AgentConfig(
            provider=provider,
            model=ModelInfo(id="fake-model", provider="test"),
            tools=[tool],
            session_dir=tmp_path / "sessions",
            workspace_dir=tmp_path,
        )
    )

    seen_events: list[str] = []
    agent.subscribe(lambda event: seen_events.append(event["type"]))

    result = await agent.run("tool-demo", "run tool")

    assert result.text == "done"
    assert result.tool_calls == 1
    assert "tool_execution_start" in seen_events
    assert "tool_execution_end" in seen_events

    history = agent.get_history("tool-demo")
    assert len(history) == 4
    tool_result_message = history[2]
    assert isinstance(tool_result_message.content, list)
    blocks = tool_result_message.content
    assert blocks[0].type == "tool_result"
    assert blocks[0].content == "echo:pong"
