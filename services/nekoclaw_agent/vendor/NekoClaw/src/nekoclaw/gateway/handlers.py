from __future__ import annotations

import asyncio
import hmac
from dataclasses import dataclass
from time import time
from typing import Any, Awaitable, Callable

from ..agent import Agent
from ..events import MiniAgentEvent
from ..models import Message
from .protocol import (
    ERROR_CODES,
    GATEWAY_EVENTS,
    GATEWAY_METHODS,
    MAX_PAYLOAD_BYTES,
    PROTOCOL_VERSION,
    TICK_INTERVAL_MS,
    error_shape,
    new_id,
)


@dataclass(eq=False)
class GwClient:
    id: str
    socket: Any
    authed: bool = False
    send_lock: asyncio.Lock | None = None


BroadcastFn = Callable[[str, object, dict[str, bool] | None], None]


@dataclass(slots=True)
class HandlerContext:
    agent: Agent
    broadcast: BroadcastFn
    clients: set[GwClient]
    token: str | None
    nonces: dict[str, str]
    started_at: int


HandlerResult = dict[str, object]
Handler = Callable[[object, GwClient, HandlerContext], Awaitable[HandlerResult]]


def _safe_equal(a: str, b: str) -> bool:
    return len(a) == len(b) and hmac.compare_digest(a.encode(), b.encode())


def _jsonify_gateway_payload(value: Any) -> Any:
    if hasattr(value, "to_dict") and callable(value.to_dict):
        return _jsonify_gateway_payload(value.to_dict())
    if isinstance(value, dict):
        return {str(key): _jsonify_gateway_payload(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonify_gateway_payload(item) for item in value]
    if isinstance(value, tuple):
        return [_jsonify_gateway_payload(item) for item in value]
    return value


async def handle_connect(params: object, client: GwClient, ctx: HandlerContext) -> HandlerResult:
    payload = params if isinstance(params, dict) else {}
    token = payload.get("token")
    nonce = payload.get("nonce")

    if ctx.token:
        if not isinstance(token, str) or not _safe_equal(token, ctx.token):
            return {"ok": False, "error": error_shape(ERROR_CODES["UNAUTHORIZED"], "invalid token")}

    expected_nonce = ctx.nonces.get(client.id)
    if expected_nonce and nonce != expected_nonce:
        return {"ok": False, "error": error_shape(ERROR_CODES["UNAUTHORIZED"], "nonce mismatch")}
    ctx.nonces.pop(client.id, None)
    client.authed = True

    hello = {
        "protocol": PROTOCOL_VERSION,
        "methods": list(GATEWAY_METHODS),
        "events": list(GATEWAY_EVENTS),
        "policy": {
            "tickIntervalMs": TICK_INTERVAL_MS,
            "maxPayloadBytes": MAX_PAYLOAD_BYTES,
        },
    }
    return {"ok": True, "payload": hello}


async def handle_chat_send(params: object, _client: GwClient, ctx: HandlerContext) -> HandlerResult:
    payload = params if isinstance(params, dict) else {}
    message = payload.get("message")
    if not isinstance(message, str) or not message:
        return {"ok": False, "error": error_shape(ERROR_CODES["INVALID_REQUEST"], "message required")}
    session_key = payload.get("sessionKey") if isinstance(payload.get("sessionKey"), str) else "main"
    run_id = new_id()
    agent_run_id = run_id
    delta_buffer = ""
    last_delta_sent_at = 0
    last_delta_sent_len = 0
    delta_throttle_ms = 150

    def _listener(event: MiniAgentEvent) -> None:
        nonlocal agent_run_id, delta_buffer, last_delta_sent_at, last_delta_sent_len
        if event.get("type") == "agent_start" and event.get("session_key") == session_key:
            agent_run_id = str(event.get("run_id"))

        event_run_id = event.get("run_id")
        if event_run_id and event_run_id != agent_run_id:
            return

        ctx.broadcast("agent", _jsonify_gateway_payload({**event, "sessionKey": session_key}), None)
        if event.get("type") == "message_delta":
            delta_buffer += str(event.get("delta", ""))
            now = int(time() * 1000)
            if now - last_delta_sent_at >= delta_throttle_ms:
                last_delta_sent_at = now
                new_text = delta_buffer[last_delta_sent_len:]
                last_delta_sent_len = len(delta_buffer)
                ctx.broadcast(
                    "chat",
                    {"runId": agent_run_id, "sessionKey": session_key, "state": "delta", "text": new_text},
                    {"dropIfSlow": True},
                )
        elif event.get("type") == "message_end":
            ctx.broadcast(
                "chat",
                {"runId": agent_run_id, "sessionKey": session_key, "state": "final", "text": event.get("text", "")},
                None,
            )
        elif event.get("type") == "agent_error":
            ctx.broadcast(
                "chat",
                {"runId": agent_run_id, "sessionKey": session_key, "state": "error", "error": event.get("error", "")},
                None,
            )

    unsubscribe = ctx.agent.subscribe(_listener)

    async def _runner() -> None:
        try:
            await ctx.agent.run(session_key, message, run_id=run_id)
        except Exception as exc:
            ctx.broadcast(
                "chat",
                {"runId": agent_run_id, "sessionKey": session_key, "state": "error", "error": str(exc)},
                None,
            )
        finally:
            unsubscribe()

    asyncio.create_task(_runner())
    return {"ok": True, "payload": {"sessionKey": session_key, "runId": run_id}}


async def handle_chat_history(params: object, _client: GwClient, ctx: HandlerContext) -> HandlerResult:
    payload = params if isinstance(params, dict) else {}
    session_key = payload.get("sessionKey") if isinstance(payload.get("sessionKey"), str) else "main"
    messages = ctx.agent.get_history(session_key)
    return {"ok": True, "payload": {"sessionKey": session_key, "messages": _jsonify_gateway_payload(messages)}}


async def handle_sessions_list(_params: object, _client: GwClient, ctx: HandlerContext) -> HandlerResult:
    sessions = await ctx.agent.list_sessions()
    return {"ok": True, "payload": {"sessions": sessions}}


async def handle_sessions_reset(params: object, _client: GwClient, ctx: HandlerContext) -> HandlerResult:
    payload = params if isinstance(params, dict) else {}
    session_key = payload.get("sessionKey") if isinstance(payload.get("sessionKey"), str) else "main"
    await ctx.agent.reset(session_key)
    return {"ok": True, "payload": {"sessionKey": session_key}}


async def handle_health(_params: object, _client: GwClient, ctx: HandlerContext) -> HandlerResult:
    authed_clients = len([client for client in ctx.clients if client.authed])
    return {
        "ok": True,
        "payload": {
            "uptimeMs": int(time() * 1000) - ctx.started_at,
            "clients": len(ctx.clients),
            "authedClients": authed_clients,
        },
    }


handlers: dict[str, Handler] = {
    "connect": handle_connect,
    "chat.send": handle_chat_send,
    "chat.history": handle_chat_history,
    "sessions.list": handle_sessions_list,
    "sessions.reset": handle_sessions_reset,
    "health": handle_health,
}
