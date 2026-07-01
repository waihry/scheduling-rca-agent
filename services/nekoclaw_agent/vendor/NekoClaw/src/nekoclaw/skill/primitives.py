from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class Skill:
    name: str
    description: str
    file_path: str
    base_dir: str
    source: str
    disable_model_invocation: bool


def extract_frontmatter(content: str) -> dict[str, str]:
    match = re.match(r"^---\r?\n([\s\S]*?)\r?\n---", content)
    if not match:
        return {}
    result: dict[str, str] = {}
    for line in match.group(1).splitlines():
        kv = re.match(r"^([a-zA-Z][\w-]*):\s*(.+)$", line)
        if kv:
            result[kv.group(1)] = kv.group(2).strip().strip("\"'")
    return result


def parse_bool(value: str | None, fallback: bool) -> bool:
    if value is None:
        return fallback
    normalized = value.strip().lower()
    if normalized in {"true", "yes", "1"}:
        return True
    if normalized in {"false", "no", "0"}:
        return False
    return fallback


def _load_skill_from_file(file_path: Path, base_dir: Path, source: str) -> Skill | None:
    if not file_path.exists():
        return None
    content = file_path.read_text(encoding="utf-8")
    frontmatter = extract_frontmatter(content)
    name = (
        frontmatter.get("name", "").strip()
        or base_dir.name.lower()
        or file_path.stem.lower()
    )
    description = frontmatter.get("description", "").strip()
    if not description:
        return None
    return Skill(
        name=name,
        description=description,
        file_path=str(file_path.resolve()),
        base_dir=str(base_dir.resolve()),
        source=source,
        disable_model_invocation=parse_bool(frontmatter.get("disable-model-invocation"), False),
    )


def load_skills_from_dir(dir_path: str | Path, source: str) -> list[Skill]:
    root = Path(dir_path)
    if not root.exists():
        return []
    skills: list[Skill] = []
    for entry in root.iterdir():
        if entry.name.startswith(".") or entry.name == "node_modules":
            continue
        if entry.is_dir():
            skill = _load_skill_from_file(entry / "SKILL.md", entry, source)
            if skill:
                skills.append(skill)
            for child in entry.rglob("SKILL.md"):
                if child.parent == entry:
                    continue
                nested_skill = _load_skill_from_file(child, child.parent, source)
                if nested_skill:
                    skills.append(nested_skill)
        elif entry.suffix.lower() == ".md":
            skill = _load_skill_from_file(entry, root, source)
            if skill:
                skills.append(skill)
    return skills


def _escape_xml(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def format_skills_for_prompt(skills: list[Skill]) -> str:
    visible = [skill for skill in skills if not skill.disable_model_invocation]
    if not visible:
        return ""
    lines = [
        "",
        "",
        "The following skills provide specialized instructions for specific tasks.",
        "Use the read tool to load a skill's file when the task matches its description.",
        "",
        "<available_skills>",
    ]
    for skill in visible:
        lines.extend(
            [
                "  <skill>",
                f"    <name>{_escape_xml(skill.name)}</name>",
                f"    <description>{_escape_xml(skill.description)}</description>",
                f"    <location>{_escape_xml(skill.file_path)}</location>",
                "  </skill>",
            ]
        )
    lines.append("</available_skills>")
    return "\n".join(lines)
