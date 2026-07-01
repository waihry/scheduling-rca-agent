from __future__ import annotations

import json
import re
from dataclasses import dataclass

from ..provider import ModelInfo, Provider, StreamOptions
from .manager import SkillEntry, SkillManager


@dataclass(slots=True)
class SkillSelection:
    skill: SkillEntry
    score: float
    reason: str


@dataclass(slots=True)
class SkillMatchResult:
    active_skill_name: str | None
    processed_message: str
    source: str | None = None
    command_name: str | None = None
    args: str | None = None
    score: float | None = None
    reason: str | None = None


class SkillMatcher:
    def __init__(
        self,
        skills: SkillManager,
        provider: Provider,
        model: ModelInfo,
        api_key: str | None,
    ) -> None:
        self.skills = skills
        self.provider = provider
        self.model = model
        self.api_key = api_key

    async def resolve(
        self,
        user_message: str,
        *,
        enable_auto_selection: bool,
    ) -> SkillMatchResult:
        match = await self.skills.match(user_message)
        if match is not None:
            user_input = match.args or ""
            return SkillMatchResult(
                active_skill_name=match.command.skill_name,
                processed_message=(
                    f'Use the "{match.command.skill_name}" skill for this request.\n\n'
                    f"User input:\n{user_input}"
                ),
                source="command",
                command_name=match.command.name,
                args=match.args,
            )

        if not enable_auto_selection:
            return SkillMatchResult(active_skill_name=None, processed_message=user_message)

        auto_selection = await self._select_skill_for_message(user_message)
        if auto_selection is None:
            return SkillMatchResult(active_skill_name=None, processed_message=user_message)

        return SkillMatchResult(
            active_skill_name=auto_selection.skill.skill.name,
            processed_message=(
                f'Use the "{auto_selection.skill.skill.name}" skill for this request.\n\n'
                f"User input:\n{user_message}"
            ),
            source="model",
            command_name="",
            args=user_message,
            score=auto_selection.score,
            reason=auto_selection.reason,
        )

    async def _select_skill_for_message(self, user_message: str) -> SkillSelection | None:
        candidates = await self.skills.list_auto_selectable()
        if not candidates:
            return None

        choices = "\n".join(
            f'- name="{entry.skill.name}" command="{entry.command_hint}" description="{entry.skill.description}"'
            for entry in candidates
        )
        router_context: dict[str, object] = {
            "system_prompt": (
                "You are Skill Selection Judge.\n"
                "Pick exactly one best skill for the user's request.\n"
                "Return strict JSON only, no markdown.\n"
                'Schema: {"skill_name":"...", "score":0.0-1.0, "reason":"..."}\n'
                'If no skill fits, return {"skill_name":"", "score":0, "reason":"none"}.\n'
                "skill_name must match one candidate name exactly."
            ),
            "messages": [
                {
                    "role": "user",
                    "content": (
                        "User request:\n"
                        f"{user_message}\n\n"
                        "Candidates:\n"
                        f"{choices}\n\n"
                        "Respond JSON only."
                    ),
                }
            ],
            "tools": [],
        }
        raw_text = await self._run_plain_model_prompt(router_context)
        parsed = self._parse_skill_selection_json(raw_text)
        if parsed is None:
            return None
        raw_name, score, reason = parsed
        if not raw_name:
            return None
        resolved_name = await self.skills.resolve_skill_name(raw_name)
        if resolved_name is None:
            return None
        resolved_skill = next((entry for entry in candidates if entry.skill.name == resolved_name), None)
        if resolved_skill is None:
            return None
        return SkillSelection(skill=resolved_skill, score=score, reason=reason)

    async def _run_plain_model_prompt(self, context: dict[str, object]) -> str:
        text_parts: list[str] = []
        async for event in self.provider.stream(
            self.model,
            context,
            StreamOptions(
                max_tokens=min(self.model.max_tokens, 512),
                api_key=self.api_key,
                temperature=0,
                reasoning="none",
            ),
        ):
            event_type = event.get("type")
            if event_type == "text_delta":
                text_parts.append(str(event.get("delta", "")))
            elif event_type == "text_end":
                return str(event.get("content", ""))
        return "".join(text_parts)

    @staticmethod
    def _parse_skill_selection_json(raw_text: str) -> tuple[str, float, str] | None:
        if not raw_text.strip():
            return None
        candidates = [raw_text.strip()]
        obj_match = re.search(r"\{[\s\S]*\}", raw_text)
        if obj_match is not None:
            candidates.insert(0, obj_match.group(0))
        parsed_obj: dict[str, object] | None = None
        for item in candidates:
            try:
                candidate = json.loads(item)
            except json.JSONDecodeError:
                continue
            if isinstance(candidate, dict):
                parsed_obj = candidate
                break
        if parsed_obj is None:
            return None

        raw_name = str(
            parsed_obj.get("skill_name")
            or parsed_obj.get("skill")
            or parsed_obj.get("name")
            or ""
        ).strip()
        score_raw = parsed_obj.get("score", 0)
        try:
            score = float(score_raw)
        except (TypeError, ValueError):
            score = 0.0
        reason = str(parsed_obj.get("reason") or "").strip()
        return raw_name, max(0.0, min(score, 1.0)), reason
