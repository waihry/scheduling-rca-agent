from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any


MiniAgentEvent = dict[str, Any]


@dataclass(slots=True)
class MiniAgentResult:
    final_text: str
    turns: int
    total_tool_calls: int
    messages: list[Any]


class MiniAgentStream:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._result: asyncio.Future[MiniAgentResult] = asyncio.get_running_loop().create_future()
        self._sentinel = object()

    def push(self, event: MiniAgentEvent) -> None:
        self._queue.put_nowait(event)

    def end(self, result: MiniAgentResult) -> None:
        if not self._result.done():
            self._result.set_result(result)
        self._queue.put_nowait(self._sentinel)

    async def result(self) -> MiniAgentResult:
        return await self._result

    def __aiter__(self) -> "MiniAgentStream":
        return self

    async def __anext__(self) -> MiniAgentEvent:
        item = await self._queue.get()
        if item is self._sentinel:
            raise StopAsyncIteration
        return item  # type: ignore[return-value]
