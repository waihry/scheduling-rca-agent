from __future__ import annotations
import argparse
import asyncio
import os
import re
import shutil
import signal
import sys
from dataclasses import dataclass, field
from pathlib import Path
from time import time
from typing import Any, Sequence

from .agent import Agent, AgentConfig, resolve_session_key
from .config import load_env_file
from .context import CHARS_PER_TOKEN_ESTIMATE, estimate_messages_tokens, prune_context_messages
from .gateway.client import GatewayClient, GatewayClientOptions
from .gateway.process_control import acquire_gateway_guard, close_all_gateways
from .gateway.server import GatewayServerOptions, start_gateway_server
from .paths import get_data_home
from .provider import ModelInfo
from .providers import OpenAICompatProvider

from prompt_toolkit import PromptSession
from prompt_toolkit.formatted_text import ANSI

# 初始化一次，别每次循环都新建
session = PromptSession()

STYLES = {
    "reset": "\x1b[0m",
    "bold": "\x1b[1m",
    "dim": "\x1b[2m",
    "black": "\x1b[30m",
    "white": "\x1b[37m",
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "blue": "\x1b[34m",
    "magenta": "\x1b[35m",
    "cyan": "\x1b[36m",
    "bg_white": "\x1b[47m",
    "bg_yellow": "\x1b[43m",
    "bg_green": "\x1b[42m",
    "bg_cyan": "\x1b[46m",
    "bg_blue": "\x1b[44m",
    "bg_magenta": "\x1b[45m",
    "bg_orange": "\x1b[48;5;208m",
}

BADGE_STYLES = {
    "system": f"{STYLES['black']}{STYLES['bg_white']}",
    "input": f"{STYLES['black']}{STYLES['bg_yellow']}",
    "user": f"{STYLES['black']}{STYLES['bg_green']}",
    "model": f"{STYLES['black']}{STYLES['bg_cyan']}",
    "tool": f"{STYLES['white']}{STYLES['bg_blue']}",
    "think": f"{STYLES['white']}{STYLES['bg_magenta']}",
    "skill": f"{STYLES['black']}{STYLES['bg_orange']}",
}

ANSI_ESCAPE_RE = re.compile(r"(\x1b\[[0-9;]*[A-Za-z])")


def _env(*names: str) -> str | None:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    return None


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


def _color(text: str, name: str) -> str:
    return f"{STYLES[name]}{text}{STYLES['reset']}"


def _badge(text: str, style_name: str) -> str:
    return f"{BADGE_STYLES[style_name]} {text} {STYLES['reset']}"


def _readline_safe_prompt(text: str) -> str:
    return ANSI_ESCAPE_RE.sub(lambda match: f"\001{match.group(1)}\002", text)


def _provider_api_key(provider_name: str, explicit: str | None) -> str | None:
    if explicit:
        return explicit
    names = ["NEKOCLAW_API_KEY"]
    if provider_name in {"openai", "openai-compatible"}:
        names.extend(["OPENAI_API_KEY"])
    if provider_name in {"qwen", "dashscope"}:
        names.extend(["DASHSCOPE_API_KEY", "QWEN_API_KEY", "OPENAI_API_KEY"])
    return _env(*names)


def _migrate_legacy_data_root(workspace_dir: Path, data_root: Path) -> None:
    legacy_root = workspace_dir / ".nekoclaw"
    if not legacy_root.exists():
        return
    if legacy_root.resolve() == data_root.resolve():
        return
    for name in ("sessions", "memory", "skills", "runtime"):
        source = legacy_root / name
        if not source.exists():
            continue
        target = data_root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=True)
        elif source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


@dataclass(slots=True)
class RuntimeOptions:
    provider_name: str
    model: str
    api_key: str
    base_url: str
    agent_id: str
    workspace_dir: Path
    session_dir: Path
    memory_dir: Path
    skills_dir: Path | None
    enable_memory: bool
    enable_skills: bool
    reasoning: str | None


@dataclass(slots=True)
class ChatPrinter:
    output_mode: str = "idle"
    last_block_kind: str | None = None
    pending_tool_args: dict[str, object] = field(default_factory=dict)
    saw_message_delta: bool = False

    def reset_terminal(self) -> None:
        sys.stdout.write("\x1b[?25h")
        sys.stdout.flush()

    def close_output_line(self) -> None:
        if self.output_mode != "idle":
            sys.stdout.write("\n")
            sys.stdout.flush()
            self.output_mode = "idle"

    def ensure_block_spacing(self, kind: str) -> None:
        if self.last_block_kind and self.last_block_kind != kind:
            sys.stdout.write("\n")
            sys.stdout.flush()
        self.last_block_kind = kind

    def clear_prompt_echo_line(self) -> None:
        sys.stdout.write("\x1b[1A\x1b[2K\r")
        sys.stdout.flush()

    def begin_thinking_line(self) -> None:
        if self.output_mode != "thinking":
            self.close_output_line()
            self.ensure_block_spacing("thinking")
            sys.stdout.write(f"{_badge('THINK', 'think')} ")
            sys.stdout.flush()
            self.output_mode = "thinking"

    def begin_assistant_line(self) -> None:
        if self.output_mode != "assistant":
            self.close_output_line()
            self.ensure_block_spacing("assistant")
            sys.stdout.write(f"{_badge('MODEL', 'model')} ")
            sys.stdout.flush()
            self.output_mode = "assistant"

    def print_system_line(self, text: str, tone: str = "info") -> None:
        self.close_output_line()
        self.ensure_block_spacing("system")
        body = text
        if tone in {"warn", "error"}:
            body = _color(text, "yellow")
        print(f"{_badge('SYS', 'system')} {body}")

    def print_skill_line(self, text: str) -> None:
        self.close_output_line()
        self.ensure_block_spacing("skill")
        print(f"{_badge('SKILL', 'skill')} {text}")

    def print_user_line(self, text: str) -> None:
        self.close_output_line()
        self.ensure_block_spacing("user")
        print(f"{_badge('USER', 'user')} {text}")

    def print_tool_line(self, text: str, is_error: bool = False) -> None:
        self.close_output_line()
        self.ensure_block_spacing("tool")
        body = _color(text, "yellow") if is_error else _color(text, "dim")
        print(f"{_badge('TOOL', 'tool')} {body}")

    def print_tool_detail_line(self, text: str, tone: str = "dim") -> None:
        self.close_output_line()
        self.ensure_block_spacing("meta")
        print(f"{_color('↳', 'dim')} {_color(text, tone)}")

    def print_meta_line(self, text: str) -> None:
        self.close_output_line()
        self.ensure_block_spacing("meta")
        print(f"{_color('↳', 'dim')} {text}")

    def print_banner(self, options: RuntimeOptions) -> None:
        print(f"{_badge('MINI', 'system')} {_color('NekoClaw', 'bold')}")
        reason = f" · thinking:{options.reasoning}" if options.reasoning else ""
        print(_color(f"  {options.provider_name} · {options.model}{reason} · {options.agent_id}", "dim"))
        print(_color(f"  {options.workspace_dir}", "dim"))
        print(_color("  /help 查看命令 · Ctrl+C 退出", "dim"))
        print()

    def on_event(self, event: dict[str, object]) -> None:
        event_type = event.get("type")
        if event_type == "agent_start":
            self.saw_message_delta = False
            run_id = str(event.get("run_id", ""))[:8]
            self.print_system_line(f"run {run_id} · {event.get('model', '')}")
            return
        if event_type == "skill_matched":
            skill_name = str(event.get("skill_name", ""))
            command_name = str(event.get("command_name", ""))
            args = str(event.get("args") or "").strip()
            source = str(event.get("source") or "command")
            detail = f"skill matched: {skill_name}"
            if source == "model":
                score_raw = event.get("score")
                score_text = ""
                try:
                    if score_raw is not None:
                        score_text = f" · score={float(score_raw):.2f}"
                except (TypeError, ValueError):
                    score_text = ""
                detail += f" (model-select{score_text})"
            elif command_name:
                detail += f" via /{command_name}"
            self.print_skill_line(detail)
            reason = str(event.get("reason") or "").strip()
            if reason:
                self.print_meta_line(_color(f"reason: {reason}", "dim"))
            if args:
                self.print_meta_line(_color(f"user input: {args}", "dim"))
            return
        if event_type == "skill_tools_error":
            skill_name = str(event.get("skill_name", ""))
            error = str(event.get("error", ""))
            self.print_system_line(f"skill tools error ({skill_name}): {error}", "error")
            return
        if event_type == "agent_error":
            self.print_system_line(f"error: {event.get('error', '')}", "error")
            return
        if event_type == "thinking_delta":
            self.begin_thinking_line()
            sys.stdout.write(_color(str(event.get("delta", "")), "dim"))
            sys.stdout.flush()
            return
        if event_type == "message_delta":
            self.begin_assistant_line()
            sys.stdout.write(str(event.get("delta", "")))
            sys.stdout.flush()
            self.saw_message_delta = True
            return
        if event_type == "message_end":
            text = str(event.get("text", ""))
            if text and not self.saw_message_delta:
                self.close_output_line()
                self.ensure_block_spacing("assistant")
                print(f"{_badge('MODEL', 'model')} {text}")
            else:
                self.close_output_line()
            self.saw_message_delta = False
            return
        if event_type == "tool_execution_start":
            tool_call_id = str(event.get("tool_call_id", ""))
            tool_args = event.get("args") or {}
            self.pending_tool_args[tool_call_id] = tool_args
            label = _format_tool_compact(str(event.get("tool_name", "")), tool_args)
            self.print_tool_line(f"• {label}")
            args_preview = _format_tool_args_preview(tool_args)
            if args_preview:
                self.print_tool_detail_line(args_preview)
            return
        if event_type == "tool_execution_end":
            tool_call_id = str(event.get("tool_call_id", ""))
            tool_args = self.pending_tool_args.pop(tool_call_id, {})
            status = "error" if bool(event.get("is_error")) else "ok"
            result_preview = _truncate_text(str(event.get("result", "")).replace("\n", " "), 140)
            tone = "yellow" if bool(event.get("is_error")) else "green"
            detail = f"{status}: {result_preview}" if result_preview else status
            self.print_tool_detail_line(detail, tone)
            return
        if event_type == "tool_skipped":
            self.print_tool_line(f"⊘ {event.get('tool_name', '')} (skipped)")


def _runtime_options(args: argparse.Namespace) -> RuntimeOptions:
    provider_name = args.provider or _env("NEKOCLAW_PROVIDER", "OPENCLAW_MINI_PROVIDER") or "openai"
    model = args.model or _env("NEKOCLAW_MODEL", "OPENCLAW_MINI_MODEL")
    if not model:
        raise SystemExit("model is required; set NEKOCLAW_MODEL/OPENCLAW_MINI_MODEL or pass --model")

    api_key = _provider_api_key(provider_name, args.api_key)
    if not api_key:
        raise SystemExit(f"api key is required for provider {provider_name}")

    default_base_url = "https://api.openai.com/v1" if provider_name in {"openai", "openai-compatible"} else ""
    base_url = args.base_url or _env("NEKOCLAW_BASE_URL", "OPENCLAW_MINI_BASE_URL", "OPENAI_BASE_URL") or default_base_url
    if not base_url:
        raise SystemExit(f"base url is required for provider {provider_name}")

    workspace_dir = Path(args.workspace or _env("NEKOCLAW_WORKSPACE", "OPENCLAW_MINI_WORKSPACE") or os.getcwd()).resolve()
    data_root = get_data_home()
    _migrate_legacy_data_root(workspace_dir, data_root)
    agent_id = args.agent or _env("NEKOCLAW_AGENT_ID", "OPENCLAW_MINI_AGENT_ID") or "main"
    skills_dir_value = args.skills_dir or _env("NEKOCLAW_SKILLS_DIR")
    raw_reasoning = args.reasoning or _env("NEKOCLAW_REASONING", "OPENCLAW_MINI_REASONING") or "medium"
    reasoning = None if raw_reasoning.strip().lower() == "none" else raw_reasoning
    return RuntimeOptions(
        provider_name=provider_name,
        model=model,
        api_key=api_key,
        base_url=base_url,
        agent_id=agent_id,
        workspace_dir=workspace_dir,
        session_dir=Path(args.session_dir).expanduser().resolve() if args.session_dir else data_root / "sessions",
        memory_dir=Path(args.memory_dir).expanduser().resolve() if args.memory_dir else data_root / "memory",
        skills_dir=Path(skills_dir_value).resolve() if skills_dir_value else None,
        enable_memory=not args.no_memory and _env_bool("NEKOCLAW_ENABLE_MEMORY", True),
        enable_skills=not args.no_skills and _env_bool("NEKOCLAW_ENABLE_SKILLS", True),
        reasoning=reasoning,
    )


def _build_agent(options: RuntimeOptions) -> Agent:
    provider_name = options.provider_name.lower()
    if provider_name in {"openai", "openai-compatible", "qwen", "dashscope"}:
        provider = OpenAICompatProvider(api_key=options.api_key, base_url=options.base_url)
    else:
        raise SystemExit(f"unsupported provider for CLI: {provider_name}")

    return Agent(
        AgentConfig(
            provider=provider,
            model=ModelInfo(id=options.model, provider=provider_name),
            agent_id=options.agent_id,
            api_key=options.api_key,
            workspace_dir=options.workspace_dir,
            session_dir=options.session_dir,
            memory_dir=options.memory_dir,
            managed_skills_dir=options.skills_dir,
            enable_memory=options.enable_memory,
            enable_skills=options.enable_skills,
            reasoning=options.reasoning,
        )
    )


def _short_path(path_value: str | None) -> str:
    if not path_value:
        return ""
    parts = path_value.split("/")
    if len(parts) > 2:
        return f".../{'/'.join(parts[-2:])}"
    return path_value


def _truncate_text(text: str, limit: int) -> str:
    stripped = text.strip()
    if len(stripped) <= limit:
        return stripped
    return f"{stripped[: max(0, limit - 3)]}..."


def _format_tool_compact(name: str, args: object) -> str:
    data = args if isinstance(args, dict) else {}
    if name == "read":
        return f"read({_short_path(str(data.get('file_path') or ''))})"
    if name == "write":
        return f"write({_short_path(str(data.get('file_path') or ''))})"
    if name == "edit":
        return f"edit({_short_path(str(data.get('file_path') or ''))})"
    if name == "list":
        return f"list({data.get('path', '.')})"
    if name == "exec":
        return f"exec(`{str(data.get('command') or '')[:50]}`)"
    if name == "grep":
        path_text = f", {data['path']}" if data.get("path") else ""
        return f"grep(\"{str(data.get('pattern') or '')}\"{path_text})"
    if name == "memory_search":
        return f"memory_search(\"{str(data.get('query') or '')[:30]}\")"
    if name == "memory_get":
        return f"memory_get({data.get('id', '')})"
    if name == "memory_save":
        return f"memory_save({str(data.get('content') or '')[:30]}...)"
    return name


def _format_tool_args_preview(args: object) -> str:
    if not isinstance(args, dict) or not args:
        return ""
    parts: list[str] = []
    for key, value in list(args.items())[:4]:
        rendered: str
        if isinstance(value, str):
            rendered = value.replace("\n", "\\n")
            rendered = _truncate_text(rendered, 60)
        else:
            rendered = _truncate_text(str(value), 60)
        parts.append(f"{key}={rendered}")
    suffix = " ..." if len(args) > 4 else ""
    return f"args: {', '.join(parts)}{suffix}"


def _history_preview(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict):
                block_type = str(block.get("type", ""))
                text_value = block.get("text")
                if block_type == "text" and text_value:
                    parts.append(str(text_value))
                else:
                    parts.append(f"[{block_type}]")
                continue
            block_type = getattr(block, "type", "")
            if block_type == "text" and getattr(block, "text", None):
                parts.append(str(getattr(block, "text")))
            else:
                parts.append(f"[{block_type}]")
        return " ".join(parts)
    return str(content)


def _resolve_gateway_chat_target(args: argparse.Namespace) -> tuple[str, str | None] | None:
    use_gateway = bool(
        getattr(args, "gateway", False)
        or getattr(args, "gateway_url", None)
        or getattr(args, "gateway_token", None)
        or _env("NEKOCLAW_CHAT_GATEWAY_URL", "NEKOCLAW_GW_URL")
    )
    if not use_gateway:
        return None
    default_port = int(_env("NEKOCLAW_GW_PORT") or 18789)
    gateway_url = args.gateway_url or _env("NEKOCLAW_CHAT_GATEWAY_URL", "NEKOCLAW_GW_URL") or f"ws://127.0.0.1:{default_port}"
    gateway_token = args.gateway_token if args.gateway_token is not None else _env("NEKOCLAW_GW_TOKEN", "OPENCLAW_MINI_GW_TOKEN")
    return gateway_url, gateway_token


async def _estimate_context_usage(agent: Agent, session_id_or_key: str) -> tuple[int, int, float]:
    history = agent.get_history(session_id_or_key)
    resolved_session_key = resolve_session_key(agent.agent_id, session_id_or_key)
    if agent.enable_context:
        pruned = prune_context_messages(history, agent.context_tokens).messages
    else:
        pruned = history
    system_prompt = await agent._build_system_prompt(resolved_session_key)
    system_tokens = max(1, (len(system_prompt) + CHARS_PER_TOKEN_ESTIMATE - 1) // CHARS_PER_TOKEN_ESTIMATE) if system_prompt else 0
    used_tokens = system_tokens + estimate_messages_tokens(pruned)
    limit_tokens = max(1, int(agent.context_tokens))
    percent = min(100.0, used_tokens * 100.0 / limit_tokens)
    return used_tokens, limit_tokens, percent


async def _print_run_summary(printer: ChatPrinter, agent: Agent, session_key: str, result: object) -> None:
    used_tokens, limit_tokens, percent = await _estimate_context_usage(agent, session_key)
    history = agent.get_history(session_key)
    turns = getattr(result, "turns", 0)
    session_turns = sum(1 for message in history if getattr(message, "role", "") == "assistant")
    tool_calls = getattr(result, "tool_calls", 0)
    memories_used = getattr(result, "memories_used", 0)
    text = str(getattr(result, "text", "") or "")
    sep = _color(" · ", "dim")
    summary = sep.join(
        [
            f"{_color(str(turns), 'cyan')} run turns",
            f"{_color(str(session_turns), 'blue')} session turns",
            f"{_color(str(tool_calls), 'yellow')} tools",
            f"{_color(str(memories_used), 'magenta')} memories",
            f"{_color(str(len(text)), 'green')} chars",
            f"ctx {_color(f'{percent:.1f}%', 'cyan')} {_color(f'({used_tokens}/{limit_tokens})', 'dim')}",
        ]
    )
    printer.print_meta_line(summary)


async def _handle_command(command_text: str, agent: Agent, session_key: str, printer: ChatPrinter) -> bool:
    command = command_text[1:].split(" ", 1)[0]
    if command == "help":
        print(
            "命令:\n"
            "  /help     显示帮助\n"
            "  /reset    重置当前会话\n"
            "  /history  显示会话历史\n"
            "  /sessions 列出所有会话\n"
            "  /quit     退出"
        )
        return False
    if command == "reset":
        await agent.reset(session_key)
        print(_color("会话已重置", "green"))
        return False
    if command == "history":
        history = agent.get_history(session_key)
        if not history:
            print(_color("暂无历史", "dim"))
            return False
        for message in history:
            role = "你" if message.role == "user" else "Agent"
            preview = _history_preview(message.content)
            print(f"{_color(role + ':', 'green' if role == '你' else 'blue')} {preview[:100]}")
        return False
    if command == "sessions":
        sessions = await agent.list_sessions()
        if not sessions:
            print(_color("暂无会话", "dim"))
            return False
        print("会话列表:")
        current = resolve_session_key(agent.agent_id, session_key)
        for item in sessions:
            suffix = _color(" (当前)", "cyan") if item == current else ""
            print(f"  - {item}{suffix}")
        return False
    if command in {"quit", "exit"}:
        printer.reset_terminal()
        print(_color("Bye!", "dim"))
        return True
    print(_color(f"未知命令: {command}", "yellow"))
    return False


async def _handle_gateway_command(
    command_text: str,
    client: GatewayClient,
    session_key: str,
    printer: ChatPrinter,
) -> bool:
    command = command_text[1:].split(" ", 1)[0]
    if command == "help":
        print(
            "命令:\n"
            "  /help     显示帮助\n"
            "  /reset    重置当前会话\n"
            "  /history  显示会话历史\n"
            "  /sessions 列出所有会话\n"
            "  /quit     退出"
        )
        return False
    if command == "reset":
        await client.request("sessions.reset", {"sessionKey": session_key})
        print(_color("会话已重置", "green"))
        return False
    if command == "history":
        response = await client.request("chat.history", {"sessionKey": session_key})
        raw_messages = response.get("messages") if isinstance(response, dict) else None
        messages = raw_messages if isinstance(raw_messages, list) else []
        if not messages:
            print(_color("暂无历史", "dim"))
            return False
        for message in messages:
            if not isinstance(message, dict):
                continue
            role_value = str(message.get("role", "assistant"))
            role = "你" if role_value == "user" else "Agent"
            preview = _history_preview(message.get("content"))
            print(f"{_color(role + ':', 'green' if role == '你' else 'blue')} {preview[:100]}")
        return False
    if command == "sessions":
        response = await client.request("sessions.list")
        raw_sessions = response.get("sessions") if isinstance(response, dict) else None
        sessions = raw_sessions if isinstance(raw_sessions, list) else []
        if not sessions:
            print(_color("暂无会话", "dim"))
            return False
        print("会话列表:")
        for item in sessions:
            if not isinstance(item, str):
                continue
            is_current = item == session_key or item.endswith(f":{session_key}")
            suffix = _color(" (当前)", "cyan") if is_current else ""
            print(f"  - {item}{suffix}")
        return False
    if command in {"quit", "exit"}:
        printer.reset_terminal()
        print(_color("Bye!", "dim"))
        return True
    print(_color(f"未知命令: {command}", "yellow"))
    return False


async def _run_chat_via_gateway(
    args: argparse.Namespace,
    session_key: str,
    gateway_url: str,
    gateway_token: str | None,
) -> int:
    printer = ChatPrinter()
    printer.print_system_line("NekoClaw (gateway chat mode)")
    printer.print_meta_line(_color(f"gateway: {gateway_url}", "dim"))
    printer.print_meta_line(_color(f"session: {session_key}", "dim"))
    printer.print_meta_line(_color("  /help 查看命令 · Ctrl+C 退出", "dim"))
    print()

    loop = asyncio.get_running_loop()
    pending_runs: dict[str, asyncio.Future[None]] = {}
    completed_runs: set[str] = set()

    def _resolve_run(run_id: str) -> None:
        waiter = pending_runs.pop(run_id, None)
        if waiter is None:
            completed_runs.add(run_id)
            return
        if not waiter.done():
            waiter.set_result(None)

    def _on_event(event: dict[str, Any]) -> None:
        event_name = event.get("event")
        payload = event.get("payload")
        if not isinstance(payload, dict):
            return
        payload_session = payload.get("sessionKey")
        if isinstance(payload_session, str) and payload_session != session_key:
            return

        if event_name == "agent":
            printer.on_event({key: value for key, value in payload.items() if key != "sessionKey"})
            return
        if event_name == "chat":
            run_id = str(payload.get("runId") or "")
            state = str(payload.get("state") or "")
            if state == "error":
                printer.print_system_line(f"error: {payload.get('error', '')}", "error")
            if run_id and state in {"final", "error"}:
                _resolve_run(run_id)
            return
        if event_name == "shutdown":
            printer.print_system_line("gateway is shutting down", "warn")

    def _on_close(code: int, reason: str) -> None:
        error = RuntimeError(f"gateway disconnected ({code}): {reason}")
        for future in list(pending_runs.values()):
            if not future.done():
                future.set_exception(error)
        pending_runs.clear()

    client = GatewayClient(
        GatewayClientOptions(
            url=gateway_url,
            token=gateway_token,
            on_event=_on_event,
            on_close=_on_close,
            auto_reconnect=False,
        )
    )
    await client.connect()

    async def _send_message_and_wait(user_text: str) -> None:
        response = await client.request("chat.send", {"sessionKey": session_key, "message": user_text})
        if not isinstance(response, dict):
            return
        run_id = str(response.get("runId") or "")
        if not run_id:
            return
        if run_id in completed_runs:
            completed_runs.discard(run_id)
            return
        waiter: asyncio.Future[None] = loop.create_future()
        pending_runs[run_id] = waiter
        await waiter

    try:
        if args.message:
            printer.print_user_line(args.message)
            if args.message.startswith("/"):
                should_exit = await _handle_gateway_command(args.message, client, session_key, printer)
                return 0 if not should_exit else 0
            await _send_message_and_wait(args.message)
            return 0

        while True:
            try:
                prompt = _readline_safe_prompt(f"{_badge('INPUT', 'input')} {_color('❯', 'green')} ")
                user_text = await session.prompt_async(ANSI(prompt))
            except EOFError:
                print()
                return 0
            printer.clear_prompt_echo_line()
            trimmed = user_text.strip()
            if not trimmed:
                continue
            printer.print_user_line(trimmed)
            if trimmed.startswith("/"):
                should_exit = await _handle_gateway_command(trimmed, client, session_key, printer)
                print()
                if should_exit:
                    return 0
                continue
            try:
                await _send_message_and_wait(trimmed)
            except Exception as exc:
                printer.close_output_line()
                printer.print_system_line(str(exc), "error")
    finally:
        await client.close()





async def _run_chat(args: argparse.Namespace) -> int:
    session_key = args.session or f"session-{int(time() * 1000)}"
    gateway_target = _resolve_gateway_chat_target(args)
    if gateway_target is not None:
        gateway_url, gateway_token = gateway_target
        return await _run_chat_via_gateway(args, session_key, gateway_url, gateway_token)

    options = _runtime_options(args)
    agent = _build_agent(options)
    printer = ChatPrinter()
    printer.print_banner(options)
    unsubscribe = agent.subscribe(printer.on_event)
    try:
        if args.message:
            printer.print_user_line(args.message)
            if args.message.startswith("/"):
                should_exit = await _handle_command(args.message, agent, session_key, printer)
                return 0 if not should_exit else 0
            result = await agent.run(session_key, args.message)
            await _print_run_summary(printer, agent, session_key, result)
            return 0

        while True:
            try:
                prompt = _readline_safe_prompt(f"{_badge('INPUT', 'input')} {_color('❯', 'green')} ")
                #user_text = await asyncio.to_thread(input, prompt)
                user_text = await session.prompt_async(ANSI(prompt))
            except EOFError:
                print()
                return 0
            printer.clear_prompt_echo_line()
            trimmed = user_text.strip()
            if not trimmed:
                continue
            printer.print_user_line(trimmed)
            if trimmed.startswith("/"):
                should_exit = await _handle_command(trimmed, agent, session_key, printer)
                print()
                if should_exit:
                    return 0
                continue
            try:
                result = await agent.run(session_key, trimmed)
            except Exception as exc:
                printer.close_output_line()
                printer.print_system_line(str(exc), "error")
                continue
            await _print_run_summary(printer, agent, session_key, result)
    finally:
        unsubscribe()


async def _run_gateway(args: argparse.Namespace) -> int:
    if args.gateway_action == "close":
        report = close_all_gateways()
        if report.found == 0:
            print("No running NekoClaw gateways.")
            return 0
        print(
            "Gateway close result: "
            f"found={report.found}, terminated={report.terminated}, "
            f"killed={report.killed}, remaining={report.remaining}"
        )
        return 0 if report.remaining == 0 else 1

    guard = acquire_gateway_guard()
    if guard is None:
        print("A NekoClaw gateway is already running on this machine.")
        print("Run `nekoclaw gateway close` first.")
        return 1

    try:
        options = _runtime_options(args)
        agent = _build_agent(options)
        token = args.token or _env("NEKOCLAW_GW_TOKEN", "OPENCLAW_MINI_GW_TOKEN")
        port = args.port
        server = await start_gateway_server(GatewayServerOptions(agent=agent, port=port, token=token))
        print("NekoClaw gateway")
        print(f"ws://127.0.0.1:{server.port}")
        print(f"token: {'***' if token else '(none)'}")
        print("Ctrl+C to stop.")

        stop_event = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                continue

        try:
            await stop_event.wait()
        finally:
            await server.close()
    finally:
        guard.release()
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nekoclaw")
    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_common_flags(subparser: argparse.ArgumentParser) -> None:
        subparser.add_argument("--provider")
        subparser.add_argument("--model")
        subparser.add_argument("--base-url")
        subparser.add_argument("--api-key")
        subparser.add_argument("--agent")
        subparser.add_argument("--workspace")
        subparser.add_argument("--session-dir")
        subparser.add_argument("--memory-dir")
        subparser.add_argument("--skills-dir")
        subparser.add_argument("--reasoning")
        subparser.add_argument("--no-memory", action="store_true")
        subparser.add_argument("--no-skills", action="store_true")

    chat = subparsers.add_parser("chat", help="run an interactive terminal chat")
    add_common_flags(chat)
    chat.add_argument("--session")
    chat.add_argument("--message")
    chat.add_argument("--gateway", action="store_true", help="chat through websocket gateway")
    chat.add_argument("--gateway-url", help="gateway websocket url, e.g. ws://127.0.0.1:18789")
    chat.add_argument("--gateway-token", help="gateway token used in connect handshake")

    gateway = subparsers.add_parser("gateway", help="run the websocket gateway server")
    add_common_flags(gateway)
    gateway.add_argument(
        "gateway_action",
        nargs="?",
        choices=["start", "close"],
        default="start",
        help="start gateway server or close all running gateways",
    )
    gateway.add_argument("--port", type=int, default=int(_env("NEKOCLAW_GW_PORT") or 18789))
    gateway.add_argument("--token")
    return parser


async def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "chat":
        return await _run_chat(args)
    if args.command == "gateway":
        return await _run_gateway(args)
    raise SystemExit(f"unknown command: {args.command}")


def main(argv: Sequence[str] | None = None) -> int:
    load_env_file()
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    return asyncio.run(_dispatch(args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
