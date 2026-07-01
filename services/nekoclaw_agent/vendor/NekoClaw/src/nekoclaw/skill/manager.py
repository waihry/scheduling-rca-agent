from __future__ import annotations

import asyncio
import importlib.util
import re
import sys
from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path
from types import ModuleType

from ..paths import get_data_home
from .primitives import Skill, extract_frontmatter, format_skills_for_prompt, load_skills_from_dir, parse_bool
from ..tools.base import Tool


@dataclass(slots=True)
class SkillInvocationPolicy:
    user_invocable: bool
    disable_model_invocation: bool
    auto_selectable: bool


@dataclass(slots=True)
class SkillToolBinding:
    module_path: str | None
    entrypoint: str = "register_tools"


@dataclass(slots=True)
class SkillEntry:
    skill: Skill
    frontmatter: dict[str, str]
    invocation: SkillInvocationPolicy
    command_hint: str
    tool_binding: SkillToolBinding


@dataclass(slots=True)
class SkillCommandSpec:
    name: str
    skill_name: str
    description: str


@dataclass(slots=True)
class SkillMatch:
    command: SkillCommandSpec
    args: str | None = None


COMMAND_MAX_LENGTH = 32
DESCRIPTION_MAX_LENGTH = 100
COMMAND_FALLBACK = "skill"


def _normalize_key(raw: str) -> str:
    return raw.strip().lower()


def _strip_quotes(value: str) -> str:
    return value.strip().strip('"').strip("'").strip()


def _parse_simple_yaml(content: str) -> dict[str, object]:
    result: dict[str, object] = {}
    current_list_key: str | None = None
    for raw_line in content.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        list_match = re.match(r"^\s*-\s+(.+)$", line)
        if list_match and current_list_key is not None:
            bucket = result.setdefault(current_list_key, [])
            if isinstance(bucket, list):
                bucket.append(_strip_quotes(list_match.group(1)))
            continue

        kv = re.match(r"^([a-zA-Z][\w-]*):\s*(.*)$", stripped)
        if not kv:
            current_list_key = None
            continue
        key = _normalize_key(kv.group(1))
        value = kv.group(2).strip()
        if not value:
            result[key] = []
            current_list_key = key
            continue
        result[key] = _strip_quotes(value)
        current_list_key = None
    return result


def _yaml_string(config: dict[str, object], key: str) -> str | None:
    raw = config.get(_normalize_key(key))
    if raw is None:
        return None
    if isinstance(raw, str):
        value = raw.strip()
        return value or None
    if isinstance(raw, (int, float, bool)):
        return str(raw)
    return None


def _resolve_skill_local_path(base_dir: Path, relative_path: str) -> Path | None:
    candidate = (base_dir / relative_path).resolve()
    try:
        candidate.relative_to(base_dir.resolve())
    except ValueError:
        return None
    return candidate


def _resolve_invocation_policy(frontmatter: dict[str, str]) -> SkillInvocationPolicy:
    disable_model_invocation = parse_bool(frontmatter.get("disable-model-invocation"), False)
    auto_selectable = parse_bool(frontmatter.get("auto-select"), not disable_model_invocation)
    if disable_model_invocation:
        auto_selectable = False
    return SkillInvocationPolicy(
        user_invocable=parse_bool(frontmatter.get("user-invocable"), True),
        disable_model_invocation=disable_model_invocation,
        auto_selectable=auto_selectable,
    )


def _read_yaml_config(skill_dir: Path) -> tuple[Path, dict[str, object]] | None:
    for name in ("skill.yaml", "skill.yml"):
        candidate = skill_dir / name
        if candidate.exists():
            try:
                content = candidate.read_text(encoding="utf-8")
            except Exception:
                return None
            return candidate, _parse_simple_yaml(content)
    return None


def _entry_from_structured_skill_dir(skill_dir: Path, source: str) -> SkillEntry | None:
    config_raw = _read_yaml_config(skill_dir)
    if config_raw is None:
        return None
    _, config = config_raw
    if not parse_bool(_yaml_string(config, "enabled"), True):
        return None

    skill_file_rel = _yaml_string(config, "skill-file") or "SKILL.md"
    skill_file = _resolve_skill_local_path(skill_dir, skill_file_rel)
    if skill_file is None or not skill_file.exists():
        return None

    try:
        content = skill_file.read_text(encoding="utf-8")
    except Exception:
        return None
    frontmatter = extract_frontmatter(content)

    name = (
        _yaml_string(config, "name")
        or frontmatter.get("name", "").strip()
        or skill_dir.name.lower()
    )
    description = (
        _yaml_string(config, "description")
        or frontmatter.get("description", "").strip()
    )
    if not description:
        return None

    merged_frontmatter = dict(frontmatter)
    for key in (
        "name",
        "description",
        "user-invocable",
        "disable-model-invocation",
        "auto-select",
    ):
        yaml_value = _yaml_string(config, key)
        if yaml_value is not None:
            merged_frontmatter[key] = yaml_value

    command_hint = _yaml_string(config, "command") or name
    tool_file_rel = _yaml_string(config, "tool-file") or "tools.py"
    tool_entrypoint = _yaml_string(config, "tool-entry") or "register_tools"
    tool_file_path = _resolve_skill_local_path(skill_dir, tool_file_rel)
    module_path = str(tool_file_path) if tool_file_path is not None and tool_file_path.exists() else None

    return SkillEntry(
        skill=Skill(
            name=name,
            description=description,
            file_path=str(skill_file.resolve()),
            base_dir=str(skill_dir.resolve()),
            source=source,
            disable_model_invocation=parse_bool(merged_frontmatter.get("disable-model-invocation"), False),
        ),
        frontmatter=merged_frontmatter,
        invocation=_resolve_invocation_policy(merged_frontmatter),
        command_hint=command_hint,
        tool_binding=SkillToolBinding(module_path=module_path, entrypoint=tool_entrypoint),
    )


def _entry_from_legacy_skill(skill: Skill) -> SkillEntry:
    try:
        frontmatter = extract_frontmatter(Path(skill.file_path).read_text(encoding="utf-8"))
    except Exception:
        frontmatter = {}
    return SkillEntry(
        skill=skill,
        frontmatter=frontmatter,
        invocation=_resolve_invocation_policy(frontmatter),
        command_hint=skill.name,
        tool_binding=SkillToolBinding(module_path=None),
    )


def _load_entries_for_root(root: Path, source: str) -> dict[str, SkillEntry]:
    loaded: dict[str, SkillEntry] = {}
    structured_dirs: set[Path] = set()
    if root.exists():
        for child in root.iterdir():
            if not child.is_dir() or child.name.startswith(".") or child.name == "node_modules":
                continue
            entry = _entry_from_structured_skill_dir(child, source)
            if entry is not None:
                loaded[entry.skill.name] = entry
                structured_dirs.add(Path(entry.skill.base_dir).resolve())

    for legacy in load_skills_from_dir(root, source):
        legacy_base = Path(legacy.base_dir).resolve()
        if legacy_base in structured_dirs:
            continue
        loaded.setdefault(legacy.name, _entry_from_legacy_skill(legacy))
    return loaded


def _load_skill_entries(workspace_dir: Path, managed_dir: Path) -> list[SkillEntry]:
    merged: dict[str, SkillEntry] = {}
    for name, entry in _load_entries_for_root(managed_dir, "managed").items():
        merged[name] = entry
    for name, entry in _load_entries_for_root(workspace_dir / "skills", "workspace").items():
        merged[name] = entry
    return list(merged.values())


def _sanitize_command_name(raw: str) -> str:
    normalized = raw.lower()
    normalized = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in normalized)
    while "__" in normalized:
        normalized = normalized.replace("__", "_")
    normalized = normalized.strip("_")
    return (normalized[:COMMAND_MAX_LENGTH] or COMMAND_FALLBACK)


def _resolve_unique_command_name(base: str, used: set[str]) -> str:
    if base.lower() not in used:
        return base
    for idx in range(2, 1000):
        suffix = f"_{idx}"
        candidate = f"{base[: max(1, COMMAND_MAX_LENGTH - len(suffix))]}{suffix}"
        if candidate.lower() not in used:
            return candidate
    return f"{base[: max(1, COMMAND_MAX_LENGTH - 2)]}_x"


def _build_skill_command_specs(entries: list[SkillEntry]) -> list[SkillCommandSpec]:
    user_invocable = [entry for entry in entries if entry.invocation.user_invocable]
    used: set[str] = set()
    specs: list[SkillCommandSpec] = []
    for entry in user_invocable:
        base = _sanitize_command_name(entry.command_hint or entry.skill.name)
        unique = _resolve_unique_command_name(base, used)
        used.add(unique.lower())
        description = entry.skill.description.strip() or entry.skill.name
        if len(description) > DESCRIPTION_MAX_LENGTH:
            description = f"{description[: DESCRIPTION_MAX_LENGTH - 1]}…"
        specs.append(SkillCommandSpec(name=unique, skill_name=entry.skill.name, description=description))
    return specs


def _normalize_for_lookup(value: str) -> str:
    return value.strip().lower().replace("_", "-").replace(" ", "-")


def _find_skill_command(commands: list[SkillCommandSpec], raw_name: str) -> SkillCommandSpec | None:
    trimmed = raw_name.strip()
    if not trimmed:
        return None
    lowered = trimmed.lower()
    normalized = _normalize_for_lookup(trimmed)
    for entry in commands:
        if entry.name.lower() == lowered or entry.skill_name.lower() == lowered:
            return entry
        if _normalize_for_lookup(entry.name) == normalized or _normalize_for_lookup(entry.skill_name) == normalized:
            return entry
    return None


def _resolve_command_invocation(input_text: str, commands: list[SkillCommandSpec]) -> SkillMatch | None:
    trimmed = input_text.strip()
    if not trimmed.startswith("/"):
        return None
    parts = trimmed[1:].split(None, 1)
    if not parts:
        return None
    command_name = parts[0].strip().lower()
    remainder = parts[1].strip() if len(parts) > 1 else None

    if command_name == "skill":
        if not remainder:
            return None
        skill_parts = remainder.split(None, 1)
        target = skill_parts[0]
        args = skill_parts[1].strip() if len(skill_parts) > 1 else None
        command = _find_skill_command(commands, target)
        return SkillMatch(command=command, args=args) if command else None

    for entry in commands:
        if entry.name.lower() == command_name:
            return SkillMatch(command=entry, args=remainder or None)
    return None


def _is_tool_like(candidate: object) -> bool:
    if candidate is None:
        return False
    name = getattr(candidate, "name", None)
    description = getattr(candidate, "description", None)
    schema = getattr(candidate, "input_schema", None)
    execute = getattr(candidate, "execute", None)
    return (
        isinstance(name, str)
        and isinstance(description, str)
        and isinstance(schema, dict)
        and callable(execute)
    )


def _import_module(module_path: Path) -> ModuleType:
    module_key = sha1(str(module_path).encode("utf-8")).hexdigest()[:16]
    module_name = f"nekoclaw_skill_tools_{module_key}"
    if module_name in sys.modules:
        module = sys.modules[module_name]
        if isinstance(module, ModuleType):
            return module

    spec = importlib.util.spec_from_file_location(module_name, module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 skill 工具模块: {module_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


class SkillManager:
    def __init__(self, workspace_dir: str | Path, managed_dir: str | Path | None = None) -> None:
        self.workspace_dir = Path(workspace_dir).resolve()
        self.managed_dir = (
            Path(managed_dir).resolve()
            if managed_dir is not None
            else get_data_home() / "skills"
        )
        self.entries: list[SkillEntry] = []
        self.commands: list[SkillCommandSpec] = []
        self._entry_index: dict[str, SkillEntry] = {}
        self._tool_cache: dict[str, list[Tool]] = {}
        self.loaded = False

    async def load_all(self) -> None:
        if self.loaded:
            return
        self.entries = _load_skill_entries(self.workspace_dir, self.managed_dir)
        self.commands = _build_skill_command_specs(self.entries)
        self._entry_index = {entry.skill.name.lower(): entry for entry in self.entries}
        self.loaded = True

    async def match(self, input_text: str) -> SkillMatch | None:
        await self.load_all()
        return _resolve_command_invocation(input_text, self.commands)

    async def get(self, name: str) -> Skill | None:
        await self.load_all()
        entry = self._entry_index.get(name.lower())
        return entry.skill if entry is not None else None

    async def list(self) -> list[Skill]:
        await self.load_all()
        return [entry.skill for entry in self.entries]

    async def list_commands(self) -> list[SkillCommandSpec]:
        await self.load_all()
        return list(self.commands)

    async def list_auto_selectable(self) -> list[SkillEntry]:
        await self.load_all()
        return [
            entry
            for entry in self.entries
            if entry.invocation.auto_selectable and not entry.invocation.disable_model_invocation
        ]

    async def resolve_skill_name(self, raw_name: str) -> str | None:
        await self.load_all()
        normalized = _normalize_for_lookup(raw_name)
        for entry in self.entries:
            if _normalize_for_lookup(entry.skill.name) == normalized:
                return entry.skill.name
        for command in self.commands:
            if _normalize_for_lookup(command.name) == normalized:
                return command.skill_name
        return None

    async def load_tools(self, skill_name: str) -> list[Tool]:
        await self.load_all()
        entry = self._entry_index.get(skill_name.lower())
        if entry is None:
            return []
        cache_key = entry.skill.name.lower()
        if cache_key in self._tool_cache:
            return list(self._tool_cache[cache_key])

        binding = entry.tool_binding
        if binding.module_path is None:
            self._tool_cache[cache_key] = []
            return []

        module_path = Path(binding.module_path)
        if not module_path.exists():
            self._tool_cache[cache_key] = []
            return []

        module = _import_module(module_path)
        loader = getattr(module, binding.entrypoint, None)
        if not callable(loader):
            raise RuntimeError(
                f'skill "{entry.skill.name}" 缺少工具注册函数: {binding.entrypoint} ({module_path})'
            )

        produced = loader()
        if asyncio.iscoroutine(produced):
            produced = await produced
        if produced is None:
            tools: list[Tool] = []
            self._tool_cache[cache_key] = tools
            return []
        if not isinstance(produced, (list, tuple)):
            raise RuntimeError(
                f'skill "{entry.skill.name}" 的工具注册返回值必须是 list[Tool] / tuple[Tool, ...]'
            )
        tools = []
        for idx, item in enumerate(produced):
            if not _is_tool_like(item):
                raise RuntimeError(
                    f'skill "{entry.skill.name}" 的第 {idx + 1} 个工具不是合法 Tool 对象'
                )
            tools.append(item)
        self._tool_cache[cache_key] = tools
        return list(tools)

    async def build_skills_prompt(self) -> str:
        await self.load_all()
        visible = [entry.skill for entry in self.entries if not entry.invocation.disable_model_invocation]
        return format_skills_for_prompt(visible)
