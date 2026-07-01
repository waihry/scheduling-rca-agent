from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

from ..sandbox import resolve_workspace_path
from .base import FunctionTool, Tool, ToolContext


async def _read(input_data: dict[str, Any], ctx: ToolContext) -> str:
    try:
        file_path = resolve_workspace_path(ctx.workspace_dir, str(input_data["file_path"]))
        limit = int(input_data.get("limit", 500))
        content = file_path.read_text(encoding="utf-8")
        lines = content.splitlines()
        return "\n".join(f"{idx + 1}\t{line}" for idx, line in enumerate(lines[:limit]))
    except Exception as exc:
        return f"错误: {exc}"


async def _write(input_data: dict[str, Any], ctx: ToolContext) -> str:
    try:
        file_path = resolve_workspace_path(ctx.workspace_dir, str(input_data["file_path"]))
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(str(input_data["content"]), encoding="utf-8")
        return f"成功写入 {input_data['file_path']}"
    except Exception as exc:
        return f"错误: {exc}"


async def _edit(input_data: dict[str, Any], ctx: ToolContext) -> str:
    try:
        file_path = resolve_workspace_path(ctx.workspace_dir, str(input_data["file_path"]))
        old_string = str(input_data["old_string"])
        new_string = str(input_data["new_string"])
        content = file_path.read_text(encoding="utf-8")
        if old_string not in content:
            return "错误: 未找到要替换的文本（请确保 old_string 与文件内容完全一致，包括空格和换行）"
        file_path.write_text(content.replace(old_string, new_string, 1), encoding="utf-8")
        return f"成功编辑 {input_data['file_path']}"
    except Exception as exc:
        return f"错误: {exc}"


async def _list(input_data: dict[str, Any], ctx: ToolContext) -> str:
    try:
        dir_path = resolve_workspace_path(ctx.workspace_dir, str(input_data.get("path", ".")))
        limit = int(input_data.get("limit", 500))
        entries = sorted(dir_path.iterdir(), key=lambda item: item.name.lower())
        lines = [f"{entry.name}/" if entry.is_dir() else entry.name for entry in entries[:limit]]
        if len(entries) > limit:
            lines.append(f"\n[已截断，共 {len(entries)} 项，仅显示前 {limit} 项]")
        return "\n".join(lines) if lines else "目录为空"
    except Exception as exc:
        return f"错误: {exc}"


def _is_text_file(path: Path) -> bool:
    return path.suffix.lower() in {
        ".py",
        ".ts",
        ".js",
        ".json",
        ".md",
        ".txt",
        ".toml",
        ".yaml",
        ".yml",
    }


async def _grep(input_data: dict[str, Any], ctx: ToolContext) -> str:
    try:
        pattern = str(input_data["pattern"])
        search_root = resolve_workspace_path(ctx.workspace_dir, str(input_data.get("path", ".")))
        regex = re.compile(pattern)
        matches: list[str] = []
        for path in search_root.rglob("*"):
            if len(matches) >= 100:
                break
            if not path.is_file() or not _is_text_file(path):
                continue
            try:
                for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                    if regex.search(line):
                        rel = path.relative_to(ctx.workspace_dir)
                        matches.append(f"{rel}:{line_no}:{line}")
                        if len(matches) >= 100:
                            break
            except Exception:
                continue
        return "\n".join(matches) if matches else "未找到匹配"
    except Exception as exc:
        return f"错误: {exc}"


async def _exec(input_data: dict[str, Any], ctx: ToolContext) -> str:
    timeout_ms = int(input_data.get("timeout", 30000))
    try:
        process = await asyncio.create_subprocess_shell(
            str(input_data["command"]),
            cwd=str(ctx.workspace_dir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_ms / 1000)
        except asyncio.TimeoutError:
            process.kill()
            await process.wait()
            return "错误: 命令执行超时"

        result = stdout.decode(errors="replace")
        err = stderr.decode(errors="replace")
        if err:
            result += f"\n[STDERR]\n{err}"
        if process.returncode not in (0, None):
            result += f"\n[EXIT CODE] {process.returncode}"
        return result[:30000]
    except Exception as exc:
        return f"错误: {exc}"


async def _memory_search(input_data: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.memory is None:
        return "记忆系统未启用"
    results = await ctx.memory.search(str(input_data["query"]), int(input_data.get("limit", 5)))
    if ctx.on_memory_search is not None:
        ctx.on_memory_search(results)
    if not results:
        return "未找到相关记忆"
    lines = [
        f"{idx + 1}. [{item.entry.id}] score={item.score:.2f} source={item.entry.source}\n   {item.snippet}"
        for idx, item in enumerate(results)
    ]
    return "\n".join(lines)


async def _memory_get(input_data: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.memory is None:
        return "记忆系统未启用"
    entry = await ctx.memory.get_by_id(str(input_data["id"]))
    if entry is None:
        return f"未找到记忆: {input_data['id']}"
    return f"[{entry.id}] {entry.content}"


async def _memory_save(input_data: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.memory is None:
        return "记忆系统未启用"
    memory_id = await ctx.memory.add(str(input_data["content"]), "memory")
    return f"已保存到长期记忆: {memory_id}"


builtin_tools: list[Tool] = [
    FunctionTool(
        name="read",
        description="读取文件内容，返回带行号的文本",
        input_schema={
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "要读取的文件路径，相对于当前工作区，例如 README.md 或 src/app.py。",
                },
                "limit": {
                    "type": "number",
                    "description": "最多返回的行数。默认 500。",
                },
            },
            "required": ["file_path"],
        },
        execute_fn=_read,
    ),
    FunctionTool(
        name="write",
        description="写入文件，会覆盖已存在的文件",
        input_schema={
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "要写入的目标文件路径，相对于当前工作区。",
                },
                "content": {
                    "type": "string",
                    "description": "要写入文件的完整文本内容，会覆盖原文件。",
                },
            },
            "required": ["file_path", "content"],
        },
        execute_fn=_write,
    ),
    FunctionTool(
        name="edit",
        description="编辑文件，替换指定文本（只替换第一个匹配）",
        input_schema={
            "type": "object",
            "properties": {
                "file_path": {
                    "type": "string",
                    "description": "要编辑的文件路径，相对于当前工作区。",
                },
                "old_string": {
                    "type": "string",
                    "description": "需要被替换的原始文本，必须与文件内容完全一致。",
                },
                "new_string": {
                    "type": "string",
                    "description": "用于替换 old_string 的新文本内容。",
                },
            },
            "required": ["file_path", "old_string", "new_string"],
        },
        execute_fn=_edit,
    ),
    FunctionTool(
        name="exec",
        description="执行 shell 命令",
        input_schema={
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "要在当前工作区执行的 shell 命令。",
                },
                "timeout": {
                    "type": "number",
                    "description": "命令超时时间，单位毫秒。默认 30000。",
                },
            },
            "required": ["command"],
        },
        execute_fn=_exec,
    ),
    FunctionTool(
        name="list",
        description="列出目录内容（按字母排序，目录以 / 结尾）",
        input_schema={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "要列出的目录路径，相对于当前工作区。默认当前目录。",
                },
                "limit": {
                    "type": "number",
                    "description": "最多返回的目录项数量。默认 500。",
                },
            },
        },
        execute_fn=_list,
    ),
    FunctionTool(
        name="grep",
        description="在文件中搜索文本（支持正则表达式）",
        input_schema={
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "要搜索的文本或正则表达式。",
                },
                "path": {
                    "type": "string",
                    "description": "搜索起始目录，相对于当前工作区。默认当前目录。",
                },
            },
            "required": ["pattern"],
        },
        execute_fn=_grep,
    ),
    FunctionTool(
        name="memory_search",
        description="检索长期记忆索引，返回相关记忆摘要列表",
        input_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "用于检索长期记忆的关键词或查询语句。",
                },
                "limit": {
                    "type": "number",
                    "description": "最多返回的记忆条目数量。默认 5。",
                },
            },
            "required": ["query"],
        },
        execute_fn=_memory_search,
    ),
    FunctionTool(
        name="memory_get",
        description="按 ID 读取一条记忆的完整内容",
        input_schema={
            "type": "object",
            "properties": {
                "id": {
                    "type": "string",
                    "description": "要读取的长期记忆 ID，通常来自 memory_search 的结果。",
                },
            },
            "required": ["id"],
        },
        execute_fn=_memory_get,
    ),
    FunctionTool(
        name="memory_save",
        description="将重要信息写入长期记忆（仅当信息值得长期保存时使用）",
        input_schema={
            "type": "object",
            "properties": {
                "content": {
                    "type": "string",
                    "description": "要写入长期记忆的内容，应为值得长期保留的重要信息。",
                },
            },
            "required": ["content"],
        },
        execute_fn=_memory_save,
    ),
]
