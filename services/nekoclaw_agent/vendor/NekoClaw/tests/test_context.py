from __future__ import annotations

from pathlib import Path

import pytest

from nekoclaw.agent import Agent, AgentConfig
from nekoclaw.context import compact_history_if_needed, prune_context_messages
from nekoclaw.models import ContentBlock, Message
from nekoclaw.provider import ModelInfo, StreamOptions


class CaptureProvider:
    def __init__(self) -> None:
        self.contexts: list[dict[str, object]] = []

    async def stream(self, model: ModelInfo, context: dict[str, object], options: StreamOptions):
        self.contexts.append(context)
        yield {"type": "text_end", "content": "ok"}


@pytest.mark.asyncio
async def test_prune_context_messages_soft_trims_large_tool_results() -> None:
    tool_result = "A" * 2500 + "B" * 2500
    messages = [
        Message(
            role="user",
            content=[ContentBlock(type="tool_result", name="exec", tool_use_id="1", content=tool_result)],
            timestamp=1,
        )
    ]
    result = prune_context_messages(messages, context_window_tokens=200)
    assert result.trimmed_tool_results == 1
    assert isinstance(result.messages[0].content, list)
    block = result.messages[0].content[0]
    assert block.type == "tool_result"
    assert "[Tool result trimmed:" in (block.content or "")


@pytest.mark.asyncio
async def test_compact_history_if_needed_returns_summary_message() -> None:
    async def summarize(params: dict[str, object]) -> str:
        return "summary text"

    messages = [
        Message(role="user", content="u" * 200, timestamp=1),
        Message(role="assistant", content="a" * 200, timestamp=2),
        Message(role="user", content="b" * 200, timestamp=3),
        Message(role="assistant", content="c" * 200, timestamp=4),
    ]
    result = await compact_history_if_needed(summarize, messages, context_window_tokens=120)
    assert result.summary == "summary text"
    assert result.summary_message is not None
    assert "summary text" in str(result.summary_message.content)


@pytest.mark.asyncio
async def test_agent_injects_workspace_context_into_system_prompt(tmp_path: Path) -> None:
    (tmp_path / "AGENTS.md").write_text("Project rules", encoding="utf-8")
    provider = CaptureProvider()
    agent = Agent(
        AgentConfig(
            provider=provider,
            model=ModelInfo(id="fake-model", provider="test"),
            session_dir=tmp_path / "sessions",
            workspace_dir=tmp_path,
        )
    )
    await agent.run("ctx-demo", "hello")
    assert provider.contexts
    system_prompt = str(provider.contexts[0]["system_prompt"])
    assert "Project Context" in system_prompt
    assert "Project rules" in system_prompt
