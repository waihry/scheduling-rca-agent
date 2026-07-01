from __future__ import annotations

from pathlib import Path

from .bootstrap import (
    DEFAULT_HEARTBEAT_FILENAME,
    DEFAULT_SOUL_FILENAME,
    build_bootstrap_context_files,
    filter_bootstrap_files_for_session,
    load_workspace_bootstrap_files,
)


class ContextLoader:
    def __init__(self, workspace_dir: str | Path, max_chars: int | None = None) -> None:
        self.workspace_dir = Path(workspace_dir).resolve()
        self.max_chars = max_chars

    async def load_bootstrap_files(self, session_key: str | None = None):
        files = await load_workspace_bootstrap_files(self.workspace_dir)
        return filter_bootstrap_files_for_session(files, session_key)

    async def build_context_prompt(self, session_key: str | None = None) -> str:
        files = await self.load_bootstrap_files(session_key)
        context_files = build_bootstrap_context_files(files, self.max_chars)
        if not context_files:
            return ""
        has_soul_file = any(item.path.lower().endswith(DEFAULT_SOUL_FILENAME.lower()) for item in context_files)
        lines = [
            "",
            "## 工作区文件 (已注入)",
            "以下文件为可编辑上下文，已注入到 Project Context：",
            "",
            "# Project Context",
            "",
            "以下项目上下文文件已加载：",
        ]
        if has_soul_file:
            lines.append("若存在 SOUL.md，请遵循其人格与语气指引，避免机械化回复（除非更高优先级指令覆盖）。")
        lines.append("")
        for item in context_files:
            lines.extend([f"## {item.path}", "", item.content, ""])
        return "\n".join(lines)

    async def has_heartbeat_tasks(self) -> bool:
        files = await load_workspace_bootstrap_files(self.workspace_dir)
        heartbeat = next((item for item in files if item.name == DEFAULT_HEARTBEAT_FILENAME and not item.missing), None)
        if not heartbeat or not heartbeat.content:
            return False
        for line in heartbeat.content.splitlines():
            trimmed = line.strip()
            if trimmed and not trimmed.startswith("#"):
                return True
        return False
