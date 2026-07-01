from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from time import time
from typing import Awaitable, Callable


@dataclass(slots=True)
class ActiveHours:
    start: str
    end: str
    timezone: str | None = None


@dataclass(slots=True)
class HeartbeatConfig:
    interval_ms: int = 30 * 60 * 1000
    heartbeat_path: str = "HEARTBEAT.md"
    active_hours: ActiveHours | None = None
    enabled: bool = True
    coalesce_ms: int = 250
    duplicate_window_ms: int = 24 * 60 * 60 * 1000


@dataclass(slots=True)
class HeartbeatResult:
    status: str
    duration_ms: int | None = None
    reason: str | None = None


HeartbeatCallback = Callable[[dict[str, str]], Awaitable[dict[str, str | None] | None]]
HeartbeatHandler = Callable[[dict[str, str | None]], Awaitable[HeartbeatResult]]


def is_content_effectively_empty(content: str) -> bool:
    no_frontmatter = re.sub(r"^---\r?\n[\s\S]*?\r?\n---\s*", "", content)
    no_comments = re.sub(r"<!--[\s\S]*?-->", "", no_frontmatter)
    return not no_comments.strip()


class HeartbeatWake:
    def __init__(self, coalesce_ms: int = 250) -> None:
        self.handler: HeartbeatHandler | None = None
        self.pending_reason: str | None = None
        self.scheduled = False
        self.running = False
        self.task: asyncio.Task | None = None
        self.coalesce_ms = coalesce_ms
        self.retry_ms = 1000

    def set_handler(self, handler: HeartbeatHandler | None) -> None:
        self.handler = handler
        if handler and self.pending_reason:
            self.schedule(self.coalesce_ms)

    def request(self, reason: str = "requested", coalesce_ms: int | None = None) -> None:
        self.pending_reason = reason
        self.schedule(coalesce_ms if coalesce_ms is not None else self.coalesce_ms)

    def schedule(self, delay_ms: int) -> None:
        if self.task and not self.task.done():
            return

        async def _run() -> None:
            await asyncio.sleep(max(0, delay_ms) / 1000)
            self.task = None
            self.scheduled = False
            active = self.handler
            if active is None:
                return
            if self.running:
                self.scheduled = True
                self.schedule(self.coalesce_ms)
                return

            reason = self.pending_reason
            self.pending_reason = None
            self.running = True
            try:
                result = await active({"reason": reason})
                if result.status == "skipped" and result.reason == "requests-in-flight":
                    self.pending_reason = reason or "retry"
                    self.schedule(self.retry_ms)
            except Exception:
                self.pending_reason = reason or "retry"
                self.schedule(self.retry_ms)
            finally:
                self.running = False
                if self.pending_reason or self.scheduled:
                    self.schedule(self.coalesce_ms)

        self.task = asyncio.create_task(_run())

    def has_pending(self) -> bool:
        return self.pending_reason is not None or (self.task is not None and not self.task.done()) or self.scheduled

    def stop(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
        self.task = None
        self.scheduled = False
        self.pending_reason = None


class HeartbeatManager:
    def __init__(self, workspace_dir: str | Path, config: HeartbeatConfig | None = None) -> None:
        self.workspace_dir = Path(workspace_dir).resolve()
        self.config = config or HeartbeatConfig()
        self.state = {
            "next_due_ms": 0,
            "task": None,
            "last_run_ms": None,
            "last_text": None,
            "last_text_at": None,
        }
        self.wake = HeartbeatWake(self.config.coalesce_ms)
        self.wake.set_handler(self._run_once_from_wake)
        self.callback: HeartbeatCallback | None = None
        self.started = False

    def on_heartbeat(self, callback: HeartbeatCallback) -> None:
        self.callback = callback

    def start(self) -> None:
        if not self.config.enabled or self.started:
            return
        self.started = True
        self._schedule_next()

    def stop(self) -> None:
        self.started = False
        self.wake.stop()
        task = self.state["task"]
        if task is not None and not task.done():
            task.cancel()
        self.state["task"] = None

    def request_now(self, reason: str = "requested") -> None:
        self.wake.request(reason)

    async def trigger(self) -> HeartbeatResult:
        return await self.run_once("requested")

    async def read_content(self) -> str | None:
        heartbeat_path = self._get_heartbeat_path()
        if not heartbeat_path.exists():
            return None
        return heartbeat_path.read_text(encoding="utf-8")

    def update_config(self, **kwargs) -> None:
        for key, value in kwargs.items():
            if hasattr(self.config, key):
                setattr(self.config, key, value)
        if self.started and self.config.enabled:
            task = self.state["task"]
            if task is not None and not task.done():
                task.cancel()
            self._schedule_next()

    def get_status(self) -> dict[str, object]:
        return {
            "enabled": self.config.enabled,
            "started": self.started,
            "next_due_ms": self.state["next_due_ms"],
            "last_run_ms": self.state["last_run_ms"],
            "interval_ms": self.config.interval_ms,
            "active_hours": self.config.active_hours,
        }

    async def _run_once_from_wake(self, opts: dict[str, str | None]) -> HeartbeatResult:
        return await self.run_once(opts.get("reason") or "requested")

    def _schedule_next(self) -> None:
        if not self.started:
            return
        now_ms = int(time() * 1000)
        last_run = self.state["last_run_ms"] or now_ms
        next_due = last_run + self.config.interval_ms
        self.state["next_due_ms"] = next_due
        delay = max(0, next_due - now_ms)

        async def _run() -> None:
            await asyncio.sleep(delay / 1000)
            self.state["task"] = None
            self.wake.request("interval")

        self.state["task"] = asyncio.create_task(_run())

    async def run_once(self, reason: str = "requested") -> HeartbeatResult:
        start_ms = int(time() * 1000)
        if not self._is_within_active_hours(start_ms):
            self.state["last_run_ms"] = start_ms
            self._schedule_next()
            return HeartbeatResult(status="skipped", reason="outside-active-hours")

        content = await self.read_content()
        if ((content is None) or is_content_effectively_empty(content)) and reason != "exec":
            self.state["last_run_ms"] = start_ms
            self._schedule_next()
            return HeartbeatResult(status="skipped", reason="empty-content")

        if self.callback is None:
            self.state["last_run_ms"] = start_ms
            self._schedule_next()
            return HeartbeatResult(status="skipped", reason="no-callback")

        try:
            result = await self.callback({"content": content or "", "reason": reason})
            reply_text = (result or {}).get("text")
            trimmed = reply_text.strip() if isinstance(reply_text, str) else ""
            duration_ms = int(time() * 1000) - start_ms
            if not trimmed:
                self.state["last_run_ms"] = start_ms
                self._schedule_next()
                return HeartbeatResult(status="ran", duration_ms=duration_ms, reason="ack")
            if self._is_duplicate_message(trimmed, start_ms):
                self.state["last_run_ms"] = start_ms
                self._schedule_next()
                return HeartbeatResult(status="skipped", duration_ms=duration_ms, reason="duplicate-message")
            self.state["last_run_ms"] = start_ms
            self.state["last_text"] = trimmed
            self.state["last_text_at"] = start_ms
            self._schedule_next()
            return HeartbeatResult(status="ran", duration_ms=duration_ms)
        except Exception:
            self.state["last_run_ms"] = start_ms
            self._schedule_next()
            return HeartbeatResult(status="failed", reason="callback-error")

    def _is_within_active_hours(self, now_ms: int) -> bool:
        active_hours = self.config.active_hours
        if active_hours is None:
            return True
        local = asyncio.get_event_loop().time()  # keep runtime happy; actual wall time below
        _ = local
        from datetime import datetime

        date = datetime.fromtimestamp(now_ms / 1000)
        current_minutes = date.hour * 60 + date.minute
        start_h, start_m = [int(item) for item in active_hours.start.split(":")]
        end_h, end_m = [int(item) for item in active_hours.end.split(":")]
        start_minutes = start_h * 60 + start_m
        end_minutes = end_h * 60 + end_m
        if end_minutes <= start_minutes:
            return current_minutes >= start_minutes or current_minutes < end_minutes
        return start_minutes <= current_minutes < end_minutes

    def _is_duplicate_message(self, text: str, now_ms: int) -> bool:
        last_text = self.state["last_text"]
        last_text_at = self.state["last_text_at"]
        if last_text is None or last_text_at is None:
            return False
        if now_ms - last_text_at >= self.config.duplicate_window_ms:
            return False
        return text.strip() == str(last_text).strip()

    def _get_heartbeat_path(self) -> Path:
        candidate = Path(self.config.heartbeat_path)
        if candidate.is_absolute():
            return candidate
        return self.workspace_dir / candidate
