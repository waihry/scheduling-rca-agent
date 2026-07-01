from __future__ import annotations

from argparse import Namespace
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from nekoclaw.agent import Agent, AgentConfig
from nekoclaw.cli import _run_chat
from nekoclaw.gateway.server import GatewayServerOptions, start_gateway_server
from nekoclaw.provider import ModelInfo, ProviderEvent, StreamOptions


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
async def test_chat_cli_can_send_message_via_gateway(tmp_path: Path) -> None:
    provider = ScriptedProvider([[{"type": "text_end", "content": "hello from gateway"}]])
    agent = Agent(
        AgentConfig(
            provider=provider,
            model=ModelInfo(id="stub-model", provider="test"),
            session_dir=tmp_path / "sessions",
            workspace_dir=tmp_path,
        )
    )
    server = await start_gateway_server(GatewayServerOptions(agent=agent, port=0, token="demo-token"))
    try:
        args = Namespace(
            session="cli-gw",
            message="ping",
            gateway=True,
            gateway_url=f"ws://127.0.0.1:{server.port}",
            gateway_token="demo-token",
            provider=None,
            model=None,
            base_url=None,
            api_key=None,
            agent=None,
            workspace=None,
            session_dir=None,
            memory_dir=None,
            skills_dir=None,
            reasoning=None,
            no_memory=False,
            no_skills=False,
        )
        exit_code = await _run_chat(args)
        assert exit_code == 0

        history = agent.get_history("cli-gw")
        assert len(history) == 2
        assert history[0].role == "user"
        assert history[1].role == "assistant"
        assert history[1].content == "hello from gateway"
    finally:
        await server.close()
