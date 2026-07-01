from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from nekoclaw.agent import Agent, AgentConfig
from nekoclaw.gateway.client import GatewayClient, GatewayClientOptions
from nekoclaw.gateway.handlers import GwClient, HandlerContext, handlers
from nekoclaw.gateway.server import GatewayServerOptions, start_gateway_server
from nekoclaw.models import Message, RunResult
from nekoclaw.provider import ModelInfo, ProviderEvent, StreamOptions


class ScriptedProvider:
    def __init__(self, turns: list[list[ProviderEvent]]) -> None:
        self.turns = turns
        self.calls = 0

    async def stream(self, model: ModelInfo, context: dict[str, object], options: StreamOptions) -> AsyncIterator[ProviderEvent]:
        current = self.turns[self.calls]
        self.calls += 1
        for event in current:
            yield event


class StubSocket:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.bufferedAmount = 0
        self.closed: list[tuple[int | None, str | None]] = []

    def send(self, data: str) -> None:
        self.sent.append(data)

    def close(self, code: int | None = None, reason: str | None = None) -> None:
        self.closed.append((code, reason))


@pytest.mark.asyncio
async def test_gateway_handlers_complete_minimal_roundtrip(tmp_path: Path) -> None:
    provider = ScriptedProvider([[{"type": "text_end", "content": "echo:ping"}]])
    agent = Agent(
        AgentConfig(
            provider=provider,
            model=ModelInfo(id="stub-model", provider="test"),
            session_dir=tmp_path / "sessions",
            workspace_dir=tmp_path,
        )
    )
    broadcasts: list[tuple[str, object]] = []
    client = GwClient(id="client-1", socket=StubSocket(), authed=False)
    ctx = HandlerContext(
        agent=agent,
        broadcast=lambda event, payload, _opts=None: broadcasts.append((event, payload)),
        clients={client},
        token="demo-token",
        nonces={client.id: "nonce-1"},
        started_at=0,
    )

    connect = await handlers["connect"]({"token": "demo-token", "nonce": "nonce-1"}, client, ctx)
    assert connect["ok"] is True
    assert client.authed is True

    health = await handlers["health"](None, client, ctx)
    assert health["ok"] is True
    assert health["payload"]["authedClients"] == 1

    chat = await handlers["chat.send"]({"sessionKey": "agent:main:gateway-test", "message": "ping"}, client, ctx)
    assert chat["ok"] is True
    await asyncio.sleep(0.05)

    final_event = next(payload for event, payload in broadcasts if event == "chat" and payload["state"] == "final")
    assert final_event["text"] == "echo:ping"

    history = await handlers["chat.history"]({"sessionKey": "agent:main:gateway-test"}, client, ctx)
    assert history["ok"] is True
    assert len(history["payload"]["messages"]) == 2


@pytest.mark.asyncio
async def test_gateway_server_and_client_roundtrip(tmp_path: Path) -> None:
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
    seen_events: list[dict[str, object]] = []
    client = GatewayClient(
        GatewayClientOptions(
            url=f"ws://127.0.0.1:{server.port}",
            token="demo-token",
            on_event=lambda event: seen_events.append(event),
        )
    )
    try:
        hello = await client.connect()
        assert hello["protocol"] == 1
        response = await client.request("chat.send", {"sessionKey": "agent:main:gw", "message": "ping"})
        assert response["sessionKey"] == "agent:main:gw"
        for _ in range(20):
            if any(event["event"] == "chat" and event["payload"]["state"] == "final" for event in seen_events):
                break
            await asyncio.sleep(0.05)
        assert any(event["event"] == "chat" and event["payload"]["state"] == "final" for event in seen_events)
        assert any(
            event["event"] == "agent"
            and event["payload"]["type"] == "agent_end"
            and len(event["payload"]["messages"]) == 2
            for event in seen_events
        )
        history = await client.request("chat.history", {"sessionKey": "agent:main:gw"})
        assert len(history["messages"]) == 2
    finally:
        await client.close()
        await server.close()
