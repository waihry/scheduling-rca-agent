from __future__ import annotations

from pathlib import Path

import pytest

from nekoclaw.agent import Agent, AgentConfig
from nekoclaw.memory import MemoryManager
from nekoclaw.provider import ModelInfo, StreamOptions


class CaptureProvider:
    def __init__(self) -> None:
        self.contexts: list[dict[str, object]] = []

    async def stream(self, model: ModelInfo, context: dict[str, object], options: StreamOptions):
        self.contexts.append(context)
        yield {"type": "text_end", "content": "ok"}


@pytest.mark.asyncio
async def test_memory_manager_add_search_get_and_clear(tmp_path: Path) -> None:
    memory = MemoryManager(tmp_path / "memory")
    memory_id = await memory.add("用户偏好：输出简洁，优先 Python。")
    results = await memory.search("Python 偏好", limit=5)
    assert results
    assert results[0].entry.id == memory_id
    loaded = await memory.get_by_id(memory_id)
    assert loaded is not None
    assert "Python" in loaded.content
    await memory.clear()
    assert await memory.get_all() == []


@pytest.mark.asyncio
async def test_memory_tools_are_exposed_when_enabled(tmp_path: Path) -> None:
    provider = CaptureProvider()
    agent = Agent(
        AgentConfig(
            provider=provider,
            model=ModelInfo(id="fake-model", provider="test"),
            session_dir=tmp_path / "sessions",
            workspace_dir=tmp_path,
            enable_memory=True,
            memory_dir=tmp_path / "memory",
        )
    )
    await agent.run("memory-demo", "hello")
    tool_names = [tool["name"] for tool in provider.contexts[0]["tools"]]
    assert "memory_search" in tool_names
    assert "memory_get" in tool_names
    assert "memory_save" in tool_names
    assert "## 记忆" in str(provider.contexts[0]["system_prompt"])


@pytest.mark.asyncio
async def test_memory_tools_are_hidden_when_disabled(tmp_path: Path) -> None:
    provider = CaptureProvider()
    agent = Agent(
        AgentConfig(
            provider=provider,
            model=ModelInfo(id="fake-model", provider="test"),
            session_dir=tmp_path / "sessions",
            workspace_dir=tmp_path,
            enable_memory=False,
            memory_dir=tmp_path / "memory",
        )
    )
    await agent.run("memory-off", "hello")
    tool_names = [tool["name"] for tool in provider.contexts[0]["tools"]]
    assert "memory_search" not in tool_names
    assert "memory_get" not in tool_names
    assert "memory_save" not in tool_names
