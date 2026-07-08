from __future__ import annotations

from ..llm import LlmClient
from .prompts import ANSWER_SYSTEM_PROMPT, answer_user_prompt
from .schemas import RcaSessionState


class AnswerGenerator:
    def __init__(self, llm: LlmClient) -> None:
        self.llm = llm

    def generate(self, state: RcaSessionState) -> str:
        if self.llm.available():
            return self.llm.chat_text(
                system=ANSWER_SYSTEM_PROMPT,
                user=answer_user_prompt(state),
                temperature=0.2,
            ).strip()
        return fallback_answer(state)


def fallback_answer(state: RcaSessionState) -> str:
    lines = [f"问题：{state.question}", ""]
    if not state.evidence_store:
        lines.append("当前没有可用于形成根因判断的结构化证据。")
        return "\n".join(lines)

    lines.append("## 当前阶段性根因判断")
    lines.append("当前证据还不完整，但可以先基于已经查询到的知识图谱事实形成阶段性判断。")
    lines.append("")
    lines.append("## 支撑证据")
    for evidence in state.evidence_store[:12]:
        lines.append(f"- {evidence.summary}")
    if state.open_questions:
        lines.append("")
        lines.append("## 仍需补充确认的信息")
        for question in state.open_questions[:5]:
            lines.append(f"- {question}")
    return "\n".join(lines)
