from __future__ import annotations

from pathlib import Path

import pytest

from nekoclaw.agent import Agent, AgentConfig
from nekoclaw.provider import ModelInfo, StreamOptions
from nekoclaw.skill.manager import SkillManager
from nekoclaw.skill.primitives import format_skills_for_prompt


class CaptureProvider:
    def __init__(self) -> None:
        self.contexts: list[dict[str, object]] = []

    async def stream(self, model: ModelInfo, context: dict[str, object], options: StreamOptions):
        self.contexts.append(context)
        yield {"type": "text_end", "content": "ok"}


class AutoSelectProvider:
    def __init__(self) -> None:
        self.contexts: list[dict[str, object]] = []

    async def stream(self, model: ModelInfo, context: dict[str, object], options: StreamOptions):
        self.contexts.append(context)
        prompt = str(context.get("system_prompt") or "")
        if "Skill Selection Judge" in prompt:
            yield {
                "type": "text_end",
                "content": '{"skill_name":"writer-helper","score":0.92,"reason":"documentation task"}',
            }
            return
        yield {"type": "text_end", "content": "ok"}


def _write_skill(
    root: Path,
    skill_dir_name: str,
    *,
    name: str,
    description: str,
    command: str,
    tool_name: str,
) -> None:
    skill_dir = root / "skills" / skill_dir_name
    skill_dir.mkdir(parents=True)
    (skill_dir / "skill.yaml").write_text(
        (
            f"name: {name}\n"
            f"description: {description}\n"
            f"command: {command}\n"
            "user-invocable: true\n"
            "tool-file: tools.py\n"
            "tool-entry: register_tools\n"
        ),
        encoding="utf-8",
    )
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\nDo the task carefully.\n",
        encoding="utf-8",
    )
    (skill_dir / "tools.py").write_text(
        (
            "from nekoclaw.tools import FunctionTool, ToolContext\n\n"
            "async def _run(input_data: dict[str, object], ctx: ToolContext) -> str:\n"
            "    return 'ok'\n\n"
            "def register_tools() -> list[FunctionTool]:\n"
            "    return [\n"
            "        FunctionTool(\n"
            f"            name=\"{tool_name}\",\n"
            "            description=\"skill local tool\",\n"
            "            input_schema={\"type\": \"object\", \"properties\": {}},\n"
            "            execute_fn=_run,\n"
            "        )\n"
            "    ]\n"
        ),
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_skill_manager_loads_yaml_skill_and_matches_commands(tmp_path: Path) -> None:
    _write_skill(
        tmp_path,
        "commit",
        name="commit-helper",
        description="Help with git commits.",
        command="commit_helper",
        tool_name="skill_commit_tool",
    )
    manager = SkillManager(tmp_path)
    commands = await manager.list_commands()
    assert commands
    match = await manager.match("/commit_helper fix login flow")
    assert match is not None
    assert match.command.skill_name == "commit-helper"
    assert match.args == "fix login flow"
    tools = await manager.load_tools("commit-helper")
    assert [tool.name for tool in tools] == ["skill_commit_tool"]


def test_skill_primitives_format_prompt() -> None:
    skills_root = Path("/tmp/nekoclaw-skill-test")
    from nekoclaw.skill.primitives import Skill

    prompt = format_skills_for_prompt(
        [
            Skill(
                name="commit-helper",
                description="Help with git commits.",
                file_path=str(skills_root / "SKILL.md"),
                base_dir=str(skills_root),
                source="workspace",
                disable_model_invocation=False,
            )
        ]
    )
    assert "<available_skills>" in prompt
    assert "<name>commit-helper</name>" in prompt


@pytest.mark.asyncio
async def test_agent_injects_skills_prompt_and_rewrites_skill_command(tmp_path: Path) -> None:
    _write_skill(
        tmp_path,
        "commit",
        name="commit-helper",
        description="Help with git commits.",
        command="commit_helper",
        tool_name="skill_commit_tool",
    )
    provider = CaptureProvider()
    agent = Agent(
        AgentConfig(
            provider=provider,
            model=ModelInfo(id="fake-model", provider="test"),
            session_dir=tmp_path / "sessions",
            workspace_dir=tmp_path,
            enable_skills=True,
            enable_memory=False,
        )
    )
    seen_events: list[dict[str, object]] = []
    agent.subscribe(lambda event: seen_events.append(event))
    await agent.run("skills-demo", "/commit_helper fix login flow")

    assert provider.contexts
    system_prompt = str(provider.contexts[0]["system_prompt"])
    assert "<available_skills>" in system_prompt
    history = agent.get_history("skills-demo")
    assert history[0].role == "user"
    assert 'Use the "commit-helper" skill for this request.' in str(history[0].content)
    tool_names = [tool["name"] for tool in provider.contexts[0]["tools"]]
    assert "skill_commit_tool" in tool_names
    assert any(
        event.get("type") == "skill_matched"
        and event.get("skill_name") == "commit-helper"
        and event.get("command_name") == "commit_helper"
        for event in seen_events
    )


@pytest.mark.asyncio
async def test_agent_auto_selects_best_skill_and_exposes_skill_tools(tmp_path: Path) -> None:
    _write_skill(
        tmp_path,
        "writer",
        name="writer-helper",
        description="Best for writing docs and documentation edits.",
        command="writer_helper",
        tool_name="skill_writer_tool",
    )
    _write_skill(
        tmp_path,
        "commit",
        name="commit-helper",
        description="Best for git commit and changelog operations.",
        command="commit_helper",
        tool_name="skill_commit_tool",
    )
    provider = AutoSelectProvider()
    agent = Agent(
        AgentConfig(
            provider=provider,
            model=ModelInfo(id="fake-model", provider="test"),
            session_dir=tmp_path / "sessions",
            workspace_dir=tmp_path,
            enable_skills=True,
            enable_memory=False,
        )
    )
    seen_events: list[dict[str, object]] = []
    agent.subscribe(lambda event: seen_events.append(event))

    await agent.run("auto-skill", "请帮我写一份 README 文档草稿")

    assert len(provider.contexts) >= 2
    router_prompt = str(provider.contexts[0].get("system_prompt", ""))
    assert "Skill Selection Judge" in router_prompt
    main_tool_names = [tool["name"] for tool in provider.contexts[-1]["tools"]]
    assert "skill_writer_tool" in main_tool_names
    assert "skill_commit_tool" not in main_tool_names
    assert any(
        event.get("type") == "skill_matched"
        and event.get("skill_name") == "writer-helper"
        and event.get("source") == "model"
        for event in seen_events
    )
