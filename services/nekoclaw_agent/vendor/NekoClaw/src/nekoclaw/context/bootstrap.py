from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DEFAULT_AGENTS_FILENAME = "AGENTS.md"
DEFAULT_SOUL_FILENAME = "SOUL.md"
DEFAULT_TOOLS_FILENAME = "TOOLS.md"
DEFAULT_IDENTITY_FILENAME = "IDENTITY.md"
DEFAULT_USER_FILENAME = "USER.md"
DEFAULT_HEARTBEAT_FILENAME = "HEARTBEAT.md"
DEFAULT_BOOTSTRAP_FILENAME = "BOOTSTRAP.md"
DEFAULT_MEMORY_FILENAME = "MEMORY.md"
DEFAULT_MEMORY_ALT_FILENAME = "memory.md"
DEFAULT_BOOTSTRAP_MAX_CHARS = 20_000
SUBAGENT_BOOTSTRAP_ALLOWLIST = {DEFAULT_AGENTS_FILENAME, DEFAULT_TOOLS_FILENAME}


@dataclass(slots=True)
class BootstrapFile:
    name: str
    path: str
    content: str | None = None
    missing: bool = False


@dataclass(slots=True)
class ContextFile:
    path: str
    content: str


def resolve_bootstrap_max_chars(max_chars: int | None = None) -> int:
    if isinstance(max_chars, int) and max_chars > 0:
        return max_chars
    return DEFAULT_BOOTSTRAP_MAX_CHARS


def _trim_bootstrap_content(content: str, file_name: str, max_chars: int) -> str:
    trimmed = content.rstrip()
    if len(trimmed) <= max_chars:
        return trimmed
    head_chars = int(max_chars * 0.7)
    tail_chars = int(max_chars * 0.2)
    head = trimmed[:head_chars]
    tail = trimmed[-tail_chars:] if tail_chars > 0 else ""
    marker = (
        f"\n[...truncated, read {file_name} for full content...]\n"
        f"…(truncated {file_name}: kept {head_chars}+{tail_chars} chars of {len(trimmed)})…\n"
    )
    return f"{head}{marker}{tail}"


def _is_subagent_session_key(session_key: str | None) -> bool:
    return bool(session_key and ":subagent:" in session_key)


async def load_workspace_bootstrap_files(dir_path: str | Path) -> list[BootstrapFile]:
    root = Path(dir_path).resolve()
    names = [
        DEFAULT_AGENTS_FILENAME,
        DEFAULT_SOUL_FILENAME,
        DEFAULT_TOOLS_FILENAME,
        DEFAULT_IDENTITY_FILENAME,
        DEFAULT_USER_FILENAME,
        DEFAULT_HEARTBEAT_FILENAME,
        DEFAULT_BOOTSTRAP_FILENAME,
        DEFAULT_MEMORY_FILENAME,
        DEFAULT_MEMORY_ALT_FILENAME,
    ]
    result: list[BootstrapFile] = []
    for name in names:
        file_path = root / name
        if file_path.exists():
            result.append(BootstrapFile(name=name, path=str(file_path), content=file_path.read_text(encoding="utf-8")))
        else:
            result.append(BootstrapFile(name=name, path=str(file_path), missing=True))
    return result


def filter_bootstrap_files_for_session(files: list[BootstrapFile], session_key: str | None = None) -> list[BootstrapFile]:
    if not _is_subagent_session_key(session_key):
        return files
    return [item for item in files if item.name in SUBAGENT_BOOTSTRAP_ALLOWLIST]


def build_bootstrap_context_files(files: list[BootstrapFile], max_chars: int | None = None) -> list[ContextFile]:
    limit = resolve_bootstrap_max_chars(max_chars)
    result: list[ContextFile] = []
    for item in files:
        if item.missing:
            result.append(ContextFile(path=item.name, content=f"[MISSING] Expected at: {item.path}"))
            continue
        content = _trim_bootstrap_content(item.content or "", item.name, limit)
        if content:
            result.append(ContextFile(path=item.name, content=content))
    return result
