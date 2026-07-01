from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol

from ..memory import MemoryManager, MemorySearchResult


@dataclass(slots=True)
class ToolContext:
    workspace_dir: Path
    session_key: str
    session_id: str | None = None
    agent_id: str | None = None
    memory: MemoryManager | None = None
    on_memory_search: Callable[[list[MemorySearchResult]], None] | None = None
    abort_event: asyncio.Event | None = None


class Tool(Protocol):
    name: str
    description: str
    input_schema: dict[str, Any]

    async def execute(self, input_data: dict[str, Any], ctx: ToolContext) -> str:
        ...


ExecuteFn = Callable[[dict[str, Any], ToolContext], Awaitable[str]]


@dataclass(slots=True)
class FunctionTool:
    name: str
    description: str
    input_schema: dict[str, Any]
    execute_fn: ExecuteFn = field(repr=False)

    async def execute(self, input_data: dict[str, Any], ctx: ToolContext) -> str:
        return await self.execute_fn(input_data, ctx)
