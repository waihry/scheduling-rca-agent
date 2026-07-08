from __future__ import annotations

import json
from typing import Any

from .schemas import RcaSessionState


PLANNER_SYSTEM_PROMPT = """
你是一个用于排程根因分析的 LLM 驱动 Action Agent。

规则：
1. 不要套用固定 RCA 模板。
2. 只能从 action_catalog 中选择下一步 action。
3. 需要综合用户问题、当前实体、已知事实、证据、待探索实体、未解决问题、已执行/失败 action。
4. 每次 action 执行后，都要判断当前 known_facts 是否足够回答用户问题。
5. 如果已经足够，返回 answer_sufficient=true，并且不要返回 next_action。
6. 如果还不够，返回 answer_sufficient=false，并且只返回一个 next_action。
7. 不要重复调用同一个实体、同一参数下已经执行或失败过的 action。
8. 优先选择能够补足缺失事实、证据或下一跳实体的 action。
9. 所有 reason、open_questions 必须使用中文。
10. 如果 debug_trace 显示刚刚复用了缓存结果，必须重新规划：先判断已有 facts/evidence 是否足够回答；如果不足，只能从 action_catalog 中未执行的 action 里选择下一步。
11. action_catalog 已经默认过滤掉当前实体上成功执行过的 action，不要选择 action_catalog 之外的工具。
12. 只返回严格 JSON，不要输出 Markdown 或解释文本。

必须返回的 JSON 结构：
{
  "answer_sufficient": false,
  "reason": "说明为什么当前证据足够或不足",
  "open_questions": ["尚未回答的关键问题"],
  "next_action": {
    "name": "action_name",
    "entity_id": "task:123 or order:xxx or item:xxx",
    "arguments": {"task_id": "123"}
  }
}
""".strip()


ANSWER_SYSTEM_PROMPT = """
你负责根据结构化知识图谱证据，生成简洁、具体的中文 RCA 回答。

规则：
1. 只回答用户实际提出的问题。
2. 不要套固定模板，但必须包含当前根因判断和证据依据。
3. 只能引用 known_facts 和 evidence_store 中已有的事实，不要编造未查到的原因。
4. 区分“已确认事实”和“仍缺失/不确定的信息”。
5. 即使 answer_sufficiency=false，也必须基于现有证据给出当前最可信的阶段性根因结论。
6. 证据不足时，回答结构应包含：当前结论、支撑证据、不确定点/缺失信息、下一步建议。
7. 不要只回答缺少哪些信息；缺失信息只能作为结论后的补充。
""".strip()


def planner_user_prompt(action_catalog: list[dict[str, Any]], state: RcaSessionState) -> str:
    payload = {
        "question": state.question,
        "task_id": state.task_id,
        "current_entities": [entity.model_dump() for entity in state.current_entities],
        "known_facts": [fact.model_dump() for fact in state.known_facts[-80:]],
        "evidence_store": [evidence.model_dump() for evidence in state.evidence_store[-60:]],
        "frontier_entities": [entity.model_dump() for entity in state.frontier_entities[-60:]],
        "executed_actions": [action.model_dump() for action in state.executed_actions],
        "failed_actions": [action.model_dump() for action in state.failed_actions],
        "open_questions": state.open_questions,
        "answer_sufficiency": state.answer_sufficiency.model_dump(),
        "debug_trace": state.debug_trace[-8:],
        "repeat_count": state.repeat_count,
        "action_catalog": action_catalog,
    }
    return json.dumps(payload, ensure_ascii=False, default=str)


def answer_user_prompt(state: RcaSessionState) -> str:
    payload = {
        "question": state.question,
        "task_id": state.task_id,
        "known_facts": [fact.model_dump() for fact in state.known_facts],
        "evidence_store": [evidence.model_dump() for evidence in state.evidence_store],
        "open_questions": state.open_questions,
        "answer_sufficiency": state.answer_sufficiency.model_dump(),
        "executed_actions": [action.model_dump() for action in state.executed_actions],
        "failed_actions": [action.model_dump() for action in state.failed_actions],
        "debug_trace": state.debug_trace[-8:],
    }
    return json.dumps(payload, ensure_ascii=False, default=str)
