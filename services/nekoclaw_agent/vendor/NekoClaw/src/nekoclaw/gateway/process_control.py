from __future__ import annotations

import json
import os
import signal
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

try:
    import fcntl
except ImportError:  # pragma: no cover - windows fallback
    fcntl = None


_LOCK_FILENAME = "gateway.lock"
_REGISTRY_FILENAME = "gateway_pids.json"


@dataclass(frozen=True, slots=True)
class _PidEntry:
    pid: int
    start: str | None = None


@dataclass(frozen=True, slots=True)
class GatewayCloseReport:
    found: int
    terminated: int
    killed: int
    remaining: int


@dataclass(slots=True)
class GatewayProcessGuard:
    lock_file: TextIO
    lock_path: Path
    registry_path: Path
    pid: int
    start: str | None
    released: bool = False

    def release(self) -> None:
        if self.released:
            return
        entries = _alive_entries(_load_entries(self.registry_path))
        keep = [entry for entry in entries if not (entry.pid == self.pid and entry.start == self.start)]
        if keep:
            _save_entries(self.registry_path, keep)
        else:
            self.registry_path.unlink(missing_ok=True)
        if fcntl is not None:
            try:
                fcntl.flock(self.lock_file.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        self.lock_file.close()
        self.released = True


def acquire_gateway_guard(runtime_dir: Path | None = None) -> GatewayProcessGuard | None:
    root = (runtime_dir or _default_gateway_runtime_dir()).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / _LOCK_FILENAME
    registry_path = root / _REGISTRY_FILENAME
    lock_file = lock_path.open("a+", encoding="utf-8")

    if fcntl is not None:
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock_file.close()
            return None
    else:  # pragma: no cover - windows fallback
        if _alive_entries(_load_entries(registry_path)):
            lock_file.close()
            return None

    pid = os.getpid()
    start = _pid_start_token(pid)
    entries = _alive_entries(_load_entries(registry_path))
    if not any(entry.pid == pid and entry.start == start for entry in entries):
        entries.append(_PidEntry(pid=pid, start=start))
    _save_entries(registry_path, entries)
    return GatewayProcessGuard(
        lock_file=lock_file,
        lock_path=lock_path,
        registry_path=registry_path,
        pid=pid,
        start=start,
    )


def close_all_gateways(
    runtime_dir: Path | None = None,
    grace_seconds: float = 1.5,
) -> GatewayCloseReport:
    root = (runtime_dir or _default_gateway_runtime_dir()).expanduser().resolve()
    registry_path = root / _REGISTRY_FILENAME
    entries = _alive_entries([*_load_entries(registry_path), *_discover_gateway_entries()])

    self_pid = os.getpid()
    self_start = _pid_start_token(self_pid)
    targets = [entry for entry in entries if not (entry.pid == self_pid and entry.start == self_start)]
    found = len(targets)

    terminated = 0
    for entry in targets:
        try:
            os.kill(entry.pid, signal.SIGTERM)
            terminated += 1
        except (ProcessLookupError, PermissionError):
            continue

    deadline = time.monotonic() + max(0.0, grace_seconds)
    while time.monotonic() < deadline:
        alive_targets = [entry for entry in targets if _entry_alive(entry)]
        if not alive_targets:
            break
        time.sleep(0.05)

    alive_targets = [entry for entry in targets if _entry_alive(entry)]
    killed = 0
    for entry in alive_targets:
        try:
            os.kill(entry.pid, signal.SIGKILL)
            killed += 1
        except (ProcessLookupError, PermissionError):
            continue

    time.sleep(0.05)
    fresh_entries = _alive_entries(_load_entries(registry_path))
    if fresh_entries:
        _save_entries(registry_path, fresh_entries)
    else:
        registry_path.unlink(missing_ok=True)

    remaining = sum(
        1
        for entry in fresh_entries
        if not (entry.pid == self_pid and entry.start == self_start)
    )
    return GatewayCloseReport(
        found=found,
        terminated=terminated,
        killed=killed,
        remaining=remaining,
    )


def _pid_start_token(pid: int) -> str | None:
    stat_path = Path(f"/proc/{pid}/stat")
    try:
        raw = stat_path.read_text(encoding="utf-8")
    except OSError:
        return None
    marker = raw.rfind(") ")
    if marker == -1:
        return None
    fields = raw[marker + 2 :].split()
    if len(fields) <= 19:
        return None
    return fields[19]


def _default_gateway_runtime_dir() -> Path:
    from ..paths import get_data_home

    return get_data_home() / "runtime"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _entry_alive(entry: _PidEntry) -> bool:
    if not _pid_alive(entry.pid):
        return False
    if entry.start is None:
        return True
    current = _pid_start_token(entry.pid)
    return current is not None and current == entry.start


def _discover_gateway_entries() -> list[_PidEntry]:
    proc_root = Path("/proc")
    if not proc_root.exists():
        return []
    entries: list[_PidEntry] = []
    for child in proc_root.iterdir():
        if not child.is_dir() or not child.name.isdigit():
            continue
        pid = int(child.name)
        cmdline = _pid_cmdline(pid).lower()
        if "gateway" not in cmdline:
            continue
        if "nekoclaw" not in cmdline and "openclaw" not in cmdline:
            continue
        entries.append(_PidEntry(pid=pid, start=_pid_start_token(pid)))
    return entries


def _pid_cmdline(pid: int) -> str:
    path = Path(f"/proc/{pid}/cmdline")
    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    return raw.replace(b"\x00", b" ").decode("utf-8", errors="replace")


def _alive_entries(entries: list[_PidEntry]) -> list[_PidEntry]:
    alive: list[_PidEntry] = []
    seen: set[tuple[int, str | None]] = set()
    for entry in entries:
        if not _entry_alive(entry):
            continue
        key = (entry.pid, entry.start)
        if key in seen:
            continue
        seen.add(key)
        alive.append(entry)
    return alive


def _load_entries(registry_path: Path) -> list[_PidEntry]:
    if not registry_path.exists():
        return []
    try:
        parsed = json.loads(registry_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    raw_entries: object
    if isinstance(parsed, dict):
        raw_entries = parsed.get("entries", parsed.get("pids", []))
    else:
        raw_entries = parsed
    if not isinstance(raw_entries, list):
        return []

    entries: list[_PidEntry] = []
    for item in raw_entries:
        entry = _entry_from_json(item)
        if entry is not None:
            entries.append(entry)
    return entries


def _entry_from_json(value: Any) -> _PidEntry | None:
    if isinstance(value, int):
        if value > 0:
            return _PidEntry(pid=value, start=None)
        return None
    if isinstance(value, dict):
        pid_raw = value.get("pid")
        if not isinstance(pid_raw, int) or pid_raw <= 0:
            return None
        start_raw = value.get("start")
        if start_raw is None:
            start = None
        else:
            start = str(start_raw)
        return _PidEntry(pid=pid_raw, start=start)
    return None


def _save_entries(registry_path: Path, entries: list[_PidEntry]) -> None:
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "entries": [{"pid": entry.pid, "start": entry.start} for entry in entries],
    }
    registry_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
