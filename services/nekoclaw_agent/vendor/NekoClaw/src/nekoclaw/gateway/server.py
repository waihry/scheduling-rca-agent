from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from time import time
from typing import Any

import websockets

from ..agent import Agent
from .handlers import GwClient, HandlerContext, handlers
from .protocol import (
    ERROR_CODES,
    HANDSHAKE_TIMEOUT_MS,
    MAX_BUFFERED_BYTES,
    TICK_INTERVAL_MS,
    error_shape,
    is_request_frame,
    new_id,
)


@dataclass(slots=True)
class GatewayServerOptions:
    agent: Agent
    port: int = 18789
    token: str | None = None


class GatewayServer:
    def __init__(
        self,
        server: websockets.asyncio.server.Server,
        port: int,
        close_cb,
    ) -> None:
        self._server = server
        self.port = port
        self._close_cb = close_cb

    async def close(self, restart_expected_ms: int | None = None) -> None:
        await self._close_cb(restart_expected_ms)


def _buffered_amount(socket: Any) -> int:
    transport = getattr(socket, "transport", None)
    if transport is None or not hasattr(transport, "get_write_buffer_size"):
        return 0
    try:
        return int(transport.get_write_buffer_size())
    except Exception:
        return 0


async def start_gateway_server(opts: GatewayServerOptions) -> GatewayServer:
    clients: set[GwClient] = set()
    nonces: dict[str, str] = {}
    started_at = int(time() * 1000)
    seq = 0

    def broadcast(event: str, payload: object, options: dict[str, bool] | None = None) -> None:
        nonlocal seq
        seq += 1
        frame = {"type": "event", "event": event, "payload": payload, "seq": seq}
        data = json.dumps(frame, ensure_ascii=False)

        async def _safe_send(client: GwClient, text: str) -> None:
            try:
                if client.send_lock is None:
                    await client.socket.send(text)
                    return
                async with client.send_lock:
                    await client.socket.send(text)
            except Exception:
                return

        for client in list(clients):
            if not client.authed:
                continue
            slow = _buffered_amount(client.socket) > MAX_BUFFERED_BYTES
            if slow and options and options.get("dropIfSlow"):
                continue
            if slow:
                asyncio.create_task(client.socket.close(code=1008, reason="slow consumer"))
                continue
            asyncio.create_task(_safe_send(client, data))

    ctx = HandlerContext(
        agent=opts.agent,
        broadcast=broadcast,
        clients=clients,
        token=opts.token,
        nonces=nonces,
        started_at=started_at,
    )

    async def _respond(socket: Any, frame_id: str, ok: bool, payload: object | None = None, error: object | None = None) -> None:
        await socket.send(json.dumps({"type": "res", "id": frame_id, "ok": ok, "payload": payload, "error": error}, ensure_ascii=False))

    async def _handler(socket: Any) -> None:
        conn_id = new_id()
        client = GwClient(id=conn_id, socket=socket, authed=False, send_lock=asyncio.Lock())
        clients.add(client)
        nonce = new_id()
        nonces[conn_id] = nonce
        async with client.send_lock:
            await socket.send(
                json.dumps(
                    {"type": "event", "event": "connect.challenge", "payload": {"nonce": nonce, "ts": int(time() * 1000)}, "seq": 0},
                    ensure_ascii=False,
                )
            )

        async def _handshake_timeout() -> None:
            await asyncio.sleep(HANDSHAKE_TIMEOUT_MS / 1000)
            if not client.authed:
                await socket.close(code=4000, reason="handshake timeout")

        handshake_task = asyncio.create_task(_handshake_timeout())
        try:
            async for raw in socket:
                try:
                    parsed = json.loads(raw)
                except Exception:
                    continue
                if not is_request_frame(parsed):
                    continue
                if not client.authed and parsed["method"] != "connect":
                    async with client.send_lock:
                        await _respond(socket, parsed["id"], False, error=error_shape(ERROR_CODES["UNAUTHORIZED"], "not authenticated"))
                    continue
                handler = handlers.get(parsed["method"])
                if handler is None:
                    async with client.send_lock:
                        await _respond(socket, parsed["id"], False, error=error_shape(ERROR_CODES["INVALID_REQUEST"], f"unknown method: {parsed['method']}"))
                    continue
                try:
                    result = await handler(parsed.get("params"), client, ctx)
                    async with client.send_lock:
                        await _respond(socket, parsed["id"], bool(result.get("ok")), payload=result.get("payload"), error=result.get("error"))
                    if parsed["method"] == "connect" and result.get("ok"):
                        handshake_task.cancel()
                except Exception as exc:
                    async with client.send_lock:
                        await _respond(socket, parsed["id"], False, error=error_shape(ERROR_CODES["UNAVAILABLE"], str(exc)))
        finally:
            handshake_task.cancel()
            clients.discard(client)
            nonces.pop(conn_id, None)

    server = await websockets.serve(_handler, "127.0.0.1", opts.port, max_size=2 * 1024 * 1024)
    actual_port = server.sockets[0].getsockname()[1] if server.sockets else opts.port

    async def _tick() -> None:
        try:
            while True:
                await asyncio.sleep(TICK_INTERVAL_MS / 1000)
                broadcast("tick", {"ts": int(time() * 1000)}, {"dropIfSlow": True})
        except asyncio.CancelledError:
            return

    tick_task = asyncio.create_task(_tick())

    async def _close(restart_expected_ms: int | None = None) -> None:
        broadcast("shutdown", {"reason": "server closing", "restartExpectedMs": restart_expected_ms}, None)
        tick_task.cancel()
        await asyncio.gather(*(client.socket.close(code=1012, reason="service restart") for client in list(clients)), return_exceptions=True)
        server.close()
        await server.wait_closed()

    return GatewayServer(server=server, port=actual_port, close_cb=_close)
