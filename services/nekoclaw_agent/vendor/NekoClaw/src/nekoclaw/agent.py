from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from time import time
from typing import Callable
from uuid import uuid4

from .agent_loop import AgentLoopParams, run_agent_loop
from .context import ContextLoader, DEFAULT_CONTEXT_WINDOW_TOKENS, compact_history_if_needed
from .events import MiniAgentEvent
from .heartbeat import HeartbeatConfig, HeartbeatManager, HeartbeatResult
from .memory import MemoryManager
from .models import Message, RunResult
from .paths import get_data_home
from .provider import ModelInfo, Provider
from .skill.matcher import SkillMatcher
from .session import SessionManager
from .skill.manager import SkillManager
from .tools import Tool, ToolContext, builtin_tools


def resolve_session_key(agent_id: str, session_id_or_key: str) -> str:
    if session_id_or_key.startswith("agent:"):
        return session_id_or_key
    return f"agent:{agent_id}:{session_id_or_key}"


@dataclass(slots=True)
class AgentConfig:
    provider: Provider
    model: ModelInfo
    api_key: str | None = None
    agent_id: str = "main"
    system_prompt: str = (
        "You are a coding assistant agent.\n"
        "Read files before editing them. Keep responses concise."
    )
    tools: list[Tool] = field(default_factory=lambda: list(builtin_tools))
    max_turns: int = 20
    session_dir: str | Path = field(default_factory=lambda: get_data_home() / "sessions")
    workspace_dir: str | Path = "."
    temperature: float | None = None
    reasoning: str | None = None
    context_tokens: int = DEFAULT_CONTEXT_WINDOW_TOKENS
    enable_context: bool = True
    context_max_chars: int | None = None
    summarize_fn: Callable[[dict[str, object]], object] | None = None
    enable_memory: bool = True
    memory_dir: str | Path = field(default_factory=lambda: get_data_home() / "memory")
    enable_skills: bool = True
    enable_skill_auto_selection: bool = True
    managed_skills_dir: str | Path | None = None
    enable_heartbeat: bool = False
    heartbeat_interval_ms: int | None = None
    heartbeat_path: str = "HEARTBEAT.md"


class Agent:
    def __init__(self, config: AgentConfig) -> None:
        self.provider = config.provider
        self.model = config.model
        self.api_key = config.api_key
        self.agent_id = config.agent_id
        self.system_prompt = config.system_prompt
        self.tools = list(config.tools)
        self.max_turns = config.max_turns
        self.workspace_dir = Path(config.workspace_dir).resolve()
        self.sessions = SessionManager(config.session_dir)
        self.temperature = config.temperature
        self.reasoning = config.reasoning
        self.context_tokens = config.context_tokens
        self.enable_context = config.enable_context
        self.context = ContextLoader(self.workspace_dir, config.context_max_chars)
        self.summarize_fn = config.summarize_fn
        self.enable_memory = config.enable_memory
        self.memory = MemoryManager(config.memory_dir)
        self.enable_skills = config.enable_skills
        self.enable_skill_auto_selection = config.enable_skill_auto_selection
        self.skills = SkillManager(self.workspace_dir, config.managed_skills_dir)
        self.skill_matcher = SkillMatcher(self.skills, self.provider, self.model, self.api_key)
        self.heartbeat = HeartbeatManager(
            self.workspace_dir,
            HeartbeatConfig(
                interval_ms=config.heartbeat_interval_ms or 30 * 60 * 1000,
                heartbeat_path=config.heartbeat_path,
                enabled=config.enable_heartbeat,
            ),
        )
        self._memories_used = 0
        self._listeners: set[Callable[[MiniAgentEvent], None]] = set()

    def subscribe(self, listener: Callable[[MiniAgentEvent], None]) -> Callable[[], None]:
        self._listeners.add(listener)

        def _unsubscribe() -> None:
            self._listeners.discard(listener)

        return _unsubscribe

    def _emit(self, event: MiniAgentEvent) -> None:
        for listener in tuple(self._listeners):
            try:
                listener(event)
            except Exception:
                continue

    async def run(self, session_id_or_key: str, user_message: str, run_id: str | None = None) -> RunResult:
        session_key = resolve_session_key(self.agent_id, session_id_or_key)
        resolved_run_id = run_id or str(uuid4())
        self._memories_used = 0
        current_messages = await self.sessions.load(session_key)
        processed_message = user_message
        active_skill_name: str | None = None
        if self.enable_skills:
            match_result = await self.skill_matcher.resolve(
                user_message,
                enable_auto_selection=self.enable_skill_auto_selection,
            )
            active_skill_name = match_result.active_skill_name
            processed_message = match_result.processed_message
            if active_skill_name is not None:
                event: dict[str, object] = {
                    "type": "skill_matched",
                    "session_key": session_key,
                    "agent_id": self.agent_id,
                    "skill_name": active_skill_name,
                    "command_name": match_result.command_name or "",
                    "args": match_result.args,
                }
                if match_result.source == "model":
                    event["source"] = "model"
                    event["score"] = match_result.score
                    event["reason"] = match_result.reason
                self._emit(event)
        user = Message(role="user", content=processed_message, timestamp=int(time() * 1000))
        await self.sessions.append(session_key, user)
        current_messages.append(user)

        self._emit(
            {
                "type": "agent_start",
                "run_id": resolved_run_id,
                "session_key": session_key,
                "agent_id": self.agent_id,
                "model": self.model.id,
            }
        )

        abort_event = asyncio.Event()
        tool_ctx = ToolContext(
            workspace_dir=self.workspace_dir,
            session_key=session_key,
            session_id=session_id_or_key,
            agent_id=self.agent_id,
            memory=self.memory if self.enable_memory else None,
            on_memory_search=lambda results: self._set_memories_used(len(results)),
            abort_event=abort_event,
        )
        compaction_summary = None
        if self.summarize_fn is not None:
            compacted = await compact_history_if_needed(
                summarize=self._summarize,
                messages=current_messages,
                context_window_tokens=self.context_tokens,
            )
            compaction_summary = compacted.summary_message
        tools_for_run = await self._resolve_tools_for_run(active_skill_name)
        system_prompt = await self._build_system_prompt(
            session_key,
            active_skill_name=active_skill_name,
            tools_for_run=tools_for_run,
        )
        stream = run_agent_loop(
            AgentLoopParams(
                run_id=resolved_run_id,
                session_key=session_key,
                agent_id=self.agent_id,
                current_messages=current_messages,
                compaction_summary=compaction_summary,
                system_prompt=system_prompt,
                tools_for_run=tools_for_run,
                tool_ctx=tool_ctx,
                model=self.model,
                provider=self.provider,
                api_key=self.api_key,
                temperature=self.temperature,
                reasoning=self.reasoning,
                max_turns=self.max_turns,
                context_tokens=self.context_tokens,
                append_message=self.sessions.append,
                get_steering_messages=self._empty_messages,
                get_follow_up_messages=self._empty_messages,
                abort_event=abort_event,
            )
        )

        async for event in stream:
            self._emit(event)

        result = await stream.result()
        return RunResult(
            run_id=resolved_run_id,
            text=result.final_text,
            turns=result.turns,
            tool_calls=result.total_tool_calls,
            memories_used=self._memories_used,
        )

    async def reset(self, session_id_or_key: str) -> None:
        await self.sessions.clear(resolve_session_key(self.agent_id, session_id_or_key))

    def get_history(self, session_id_or_key: str) -> list[Message]:
        return self.sessions.get(resolve_session_key(self.agent_id, session_id_or_key))

    async def list_sessions(self) -> list[str]:
        return await self.sessions.list()

    async def _build_system_prompt(
        self,
        session_key: str,
        active_skill_name: str | None = None,
        tools_for_run: list[Tool] | None = None,
    ) -> str:
        prompt = self.system_prompt
        if self.enable_context:
            context_prompt = await self.context.build_context_prompt(session_key)
            if context_prompt:
                prompt += context_prompt
        if self.enable_skills:
            skills_prompt = await self.skills.build_skills_prompt()
            if skills_prompt:
                prompt += "\n\n## Skills (mandatory)"
                prompt += "\nBefore replying: scan <available_skills> <description> entries."
                prompt += '\n- If exactly one skill clearly applies: read its SKILL.md at <location> with `read`, then follow it.'
                prompt += "\n- If multiple could apply: choose the most specific one, then read/follow it."
                prompt += "\n- If none clearly apply: do not read any SKILL.md."
                prompt += "\nConstraints: never read more than one skill up front; only read after selecting."
                prompt += skills_prompt
        if active_skill_name:
            selected_skill = await self.skills.get(active_skill_name)
            if selected_skill is not None:
                prompt += "\n\n## Selected Skill (fixed for this turn)"
                prompt += f'\n- Use "{selected_skill.name}" as the only active skill for this turn.'
                prompt += "\n- The selected skill instructions are already embedded below. Do not read SKILL.md before using the skill."
                prompt += "\n- If the user request requires tool use, call the skill tools immediately instead of describing a plan."
                try:
                    skill_text = Path(selected_skill.file_path).read_text(encoding="utf-8")
                except Exception as exc:
                    skill_text = f"[Failed to load selected skill instructions: {exc}]"
                prompt += "\n\n<selected_skill_instructions>\n"
                prompt += skill_text
                prompt += "\n</selected_skill_instructions>"
        effective_tools = (
            tools_for_run
            if tools_for_run is not None
            else await self._resolve_tools_for_run(active_skill_name)
        )
        available_tools = {tool.name for tool in effective_tools}
        if self.enable_memory and ("memory_search" in available_tools or "memory_save" in available_tools):
            prompt += (
                "\n\n## 记忆\n"
                "- 回答涉及历史、偏好、决定时：先用 memory_search 查找，再用 memory_get 拉取细节\n"
                "- 遇到值得长期保存的信息（用户偏好、关键决策、重要事实）：用 memory_save 写入\n"
                "- 不要保存日常闲聊或一次性查询"
            )
        return prompt

    async def _summarize(self, params: dict[str, object]) -> str:
        if self.summarize_fn is None:
            raise RuntimeError("summarize_fn is not configured")
        result = self.summarize_fn(params)
        if asyncio.iscoroutine(result):
            return await result
        return str(result)

    async def _resolve_tools_for_run(self, active_skill_name: str | None = None) -> list[Tool]:
        base_tools = list(self.tools) if self.enable_memory else [
            tool for tool in self.tools if tool.name not in {"memory_search", "memory_get", "memory_save"}
        ]
        if not self.enable_skills or not active_skill_name:
            return base_tools
        try:
            skill_tools = await self.skills.load_tools(active_skill_name)
        except Exception as exc:
            self._emit(
                {
                    "type": "skill_tools_error",
                    "agent_id": self.agent_id,
                    "skill_name": active_skill_name,
                    "error": str(exc),
                }
            )
            return base_tools

        merged = list(base_tools)
        seen_names = {tool.name.lower() for tool in merged}
        for tool in skill_tools:
            lowered = tool.name.lower()
            if lowered in seen_names:
                continue
            merged.append(tool)
            seen_names.add(lowered)
        return merged

    def _set_memories_used(self, count: int) -> None:
        self._memories_used = count

    def start_heartbeat(self, callback: Callable[[str, str], None] | None = None) -> None:
        if callback is not None:
            async def _wrapped(opts: dict[str, str]) -> dict[str, str | None] | None:
                callback(opts["content"], opts["reason"])
                return None
            self.heartbeat.on_heartbeat(_wrapped)
        self.heartbeat.start()

    def stop_heartbeat(self) -> None:
        self.heartbeat.stop()

    async def trigger_heartbeat(self) -> HeartbeatResult:
        return await self.heartbeat.trigger()

    @staticmethod
    async def _empty_messages() -> list[Message]:
        return []
