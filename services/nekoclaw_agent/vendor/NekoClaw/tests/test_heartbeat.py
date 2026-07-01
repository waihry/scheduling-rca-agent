from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from nekoclaw.heartbeat import HeartbeatConfig, HeartbeatManager, is_content_effectively_empty


@pytest.mark.asyncio
async def test_heartbeat_empty_content_detection() -> None:
    assert is_content_effectively_empty("---\ntitle: x\n---\n<!-- note -->\n")
    assert not is_content_effectively_empty("Do the thing")


@pytest.mark.asyncio
async def test_heartbeat_trigger_reads_file_and_invokes_callback(tmp_path: Path) -> None:
    (tmp_path / "HEARTBEAT.md").write_text("Check background work", encoding="utf-8")
    manager = HeartbeatManager(tmp_path, HeartbeatConfig(enabled=True))
    seen: list[tuple[str, str]] = []

    async def callback(opts: dict[str, str]):
        seen.append((opts["reason"], opts["content"]))
        return {"text": "notify"}

    manager.on_heartbeat(callback)
    result = await manager.trigger()
    assert result.status == "ran"
    assert seen == [("requested", "Check background work")]


@pytest.mark.asyncio
async def test_heartbeat_duplicate_message_is_suppressed(tmp_path: Path) -> None:
    (tmp_path / "HEARTBEAT.md").write_text("Reminder", encoding="utf-8")
    manager = HeartbeatManager(tmp_path, HeartbeatConfig(enabled=True))

    async def callback(opts: dict[str, str]):
        return {"text": "same-message"}

    manager.on_heartbeat(callback)
    first = await manager.trigger()
    second = await manager.trigger()
    assert first.status == "ran"
    assert second.status == "skipped"
    assert second.reason == "duplicate-message"


@pytest.mark.asyncio
async def test_heartbeat_request_now_coalesces(tmp_path: Path) -> None:
    (tmp_path / "HEARTBEAT.md").write_text("Wake up", encoding="utf-8")
    manager = HeartbeatManager(tmp_path, HeartbeatConfig(enabled=True, coalesce_ms=10))
    calls: list[str] = []

    async def callback(opts: dict[str, str]):
        calls.append(opts["reason"])
        await asyncio.sleep(0.02)
        return {"text": None}

    manager.on_heartbeat(callback)
    manager.request_now("requested")
    manager.request_now("requested")
    await asyncio.sleep(0.05)
    assert len(calls) >= 1
