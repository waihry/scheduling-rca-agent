from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Callable

import websockets

from .protocol import REQUEST_TIMEOUT_MS, TICK_INTERVAL_MS, is_event_frame, is_response_frame, new_id


@dataclass(slots=True)
class GatewayClientOptions:
    url: str
    token: str | None = None
    on_event: Callable[[dict[str, Any]], None] | None = None
    on_close: Callable[[int, str], None] | None = None
    on_connect: Callable[[dict[str, Any]], None] | None = None
    on_gap: Callable[[dict[str, int]], None] | None = None
    auto_reconnect: bool = True


class GatewayClient:
    def __init__(self, opts: GatewayClientOptions) -> None:
        self.opts = opts
        self.ws = None
        self.pending: dict[str, tuple[asyncio.Future, asyncio.TimerHandle]] = {}
        self.last_seq: int | None = None
        self.closed = False
        self.backoff_ms = 1000
        self.max_backoff_ms = 30_000
        self.tick_interval_ms = TICK_INTERVAL_MS
        self.last_tick: int | None = None
        self.reader_task: asyncio.Task | None = None
        self.tick_task: asyncio.Task | None = None
        self.handshake_future: asyncio.Future | None = None

    async def connect(self) -> dict[str, Any]:
        self.closed = False
        self.ws = await websockets.connect(self.opts.url, max_size=2 * 1024 * 1024)
        self.handshake_future = asyncio.get_running_loop().create_future()
        self.reader_task = asyncio.create_task(self._reader())
        return await self.handshake_future

    async def request(self, method: str, params: object | None = None) -> Any:
        if self.ws is None:
            raise RuntimeError("not connected")
        frame_id = new_id()
        frame = {"type": "req", "id": frame_id, "method": method, "params": params}
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()

        def _timeout() -> None:
            if frame_id in self.pending:
                self.pending.pop(frame_id, None)
                if not future.done():
                    future.set_exception(RuntimeError(f"request timeout: {method}"))

        timer = loop.call_later(REQUEST_TIMEOUT_MS / 1000, _timeout)
        self.pending[frame_id] = (future, timer)
        await self.ws.send(json.dumps(frame, ensure_ascii=False))
        return await future

    async def close(self) -> None:
        self.closed = True
        if self.tick_task and not self.tick_task.done():
            self.tick_task.cancel()
        if self.ws is not None:
            await self.ws.close()
        self._flush_pending_errors(RuntimeError("client closed"))

    async def _reader(self) -> None:
        assert self.ws is not None
        code = 1000
        reason = ""
        try:
            async for raw in self.ws:
                parsed = json.loads(raw)
                if is_response_frame(parsed):
                    pending = self.pending.pop(parsed["id"], None)
                    if pending is None:
                        continue
                    future, timer = pending
                    timer.cancel()
                    if parsed["ok"]:
                        future.set_result(parsed.get("payload"))
                    else:
                        future.set_exception(RuntimeError((parsed.get("error") or {}).get("message", "request failed")))
                    continue

                if is_event_frame(parsed):
                    seq = parsed.get("seq")
                    if isinstance(seq, int) and seq > 0:
                        if self.last_seq is not None and seq > self.last_seq + 1 and self.opts.on_gap is not None:
                            self.opts.on_gap({"expected": self.last_seq + 1, "received": seq})
                        self.last_seq = seq
                    if parsed["event"] == "tick":
                        self.last_tick = int(asyncio.get_running_loop().time() * 1000)
                    if parsed["event"] == "connect.challenge":
                        payload = parsed.get("payload") or {}
                        asyncio.create_task(self._complete_handshake(payload.get("nonce")))
                        continue
                    if self.opts.on_event is not None:
                        self.opts.on_event(parsed)
        except Exception:
            pass
        finally:
            if self.ws is not None:
                code = getattr(self.ws, "close_code", 1006) or 1006
                reason = str(getattr(self.ws, "close_reason", "") or "")
            self.ws = None
            if self.tick_task and not self.tick_task.done():
                self.tick_task.cancel()
            self._flush_pending_errors(RuntimeError(f"connection closed ({code})"))
            if self.opts.on_close is not None:
                self.opts.on_close(code, reason)
            if not self.closed and self.opts.auto_reconnect:
                asyncio.create_task(self._schedule_reconnect())

    async def _complete_handshake(self, nonce: object) -> None:
        try:
            hello = await self.request("connect", {"token": self.opts.token, "nonce": nonce})
        except Exception as exc:
            if self.handshake_future is not None and not self.handshake_future.done():
                self.handshake_future.set_exception(exc)
            return
        if isinstance(hello, dict) and isinstance(hello.get("policy"), dict):
            self.tick_interval_ms = int(hello["policy"].get("tickIntervalMs", self.tick_interval_ms))
        self.backoff_ms = 1000
        self._start_tick_watch()
        if self.handshake_future is not None and not self.handshake_future.done():
            self.handshake_future.set_result(hello)
        elif self.opts.on_connect is not None and isinstance(hello, dict):
            self.opts.on_connect(hello)

    async def _schedule_reconnect(self) -> None:
        delay = self.backoff_ms
        self.backoff_ms = min(self.backoff_ms * 2, self.max_backoff_ms)
        await asyncio.sleep(delay / 1000)
        if self.closed:
            return
        self.last_seq = None
        self.last_tick = None
        try:
            await self.connect()
        except Exception:
            if not self.closed and self.opts.auto_reconnect:
                asyncio.create_task(self._schedule_reconnect())

    def _start_tick_watch(self) -> None:
        if self.tick_task and not self.tick_task.done():
            self.tick_task.cancel()
        self.last_tick = int(asyncio.get_running_loop().time() * 1000)

        async def _watch() -> None:
            interval = max(self.tick_interval_ms, 1000)
            try:
                while True:
                    await asyncio.sleep(interval / 1000)
                    if self.closed or self.last_tick is None or self.ws is None:
                        continue
                    now = int(asyncio.get_running_loop().time() * 1000)
                    if now - self.last_tick > self.tick_interval_ms * 2:
                        await self.ws.close(code=4000, reason="tick timeout")
                        return
            except asyncio.CancelledError:
                return

        self.tick_task = asyncio.create_task(_watch())

    def _flush_pending_errors(self, err: Exception) -> None:
        for _, (future, timer) in list(self.pending.items()):
            timer.cancel()
            if not future.done():
                future.set_exception(err)
        self.pending.clear()
