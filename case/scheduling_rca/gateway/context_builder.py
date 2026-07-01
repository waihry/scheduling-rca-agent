"""上下文构建器：构造 get_current_context 的返回内容。"""

from __future__ import annotations

from typing import Any

from ..ontology.action_schemas import ActionResult
from ..ontology.ontology_service import get_actions_for_entity, get_action_spec
from ..state.rca_state import RCAState
from .context_limiter import (
    limit_evidence_summary,
    limit_frontier,
    limit_observations,
    trim_entity_list,
)


def build_current_context(state: RCAState) -> dict[str, Any]:
    """构建当前上下文，返回给 LLM。

    规则：
    1. 只返回当前实体摘要
    2. 只返回最近 3~5 步 observation
    3. 只返回 Top 3~5 frontier
    4. evidence 只返回 brief
    """
    if state.current_entity is None:
        return {
            "error": "no_current_entity",
            "message": "当前会话没有活动实体。请先调用 start_rca_session。",
        }

    available_actions = get_actions_for_entity(state.current_entity.type)
    recent_obs = limit_observations(state, 5)
    top_frontier = limit_frontier(state, 3)

    known_facts: list[str] = []
    if state.step_count == 0:
        known_facts.append(f"当前 RCA 从 {state.current_entity.type} 节点开始。")
    if state.hypotheses:
        known_facts.append(f"已标记 {len(state.hypotheses)} 条异常假设。")

    return {
        "current_entity": {
            "type": state.current_entity.type,
            "id": state.current_entity.id,
            "label": state.current_entity.label,
            "summary": state.current_entity.summary,
        },
        "known_facts": known_facts,
        "recent_observations": recent_obs,
        "frontier_entities": trim_entity_list(top_frontier, 3),
        "available_actions": [
            {
                "name": a.name,
                "description": a.description,
                "entity_type": a.entity_type,
                "risk_level": a.risk_level,
                "returns": a.returns,
                "next_entity_types": a.next_entity_types,
            }
            for a in available_actions
        ],
        "evidence_summary": limit_evidence_summary(state, 5),
        "step_count": state.step_count,
        "reasoning_constraints": [
            "只能选择 available_actions 中的 action。",
            "不能跳过证据直接下结论。",
            "不要假设延期成本等于订单欠交。",
            "关系属性也是 RCA 证据来源。",
            "如果当前路径无证据，使用 backtrack_focus 回退。",
        ],
    }


def build_action_observation(state: RCAState, result: ActionResult) -> dict[str, Any]:
    """构建 action 执行后返回给 LLM 的 observation。"""
    observation = {
        "action_name": result.action_name,
        "status": result.status,
        "observation": result.observation,
    }

    if result.new_entities:
        observation["discovered_entities"] = trim_entity_list(result.new_entities, 10)

    if result.anomaly_labels:
        observation["anomaly_signals"] = result.anomaly_labels

    if result.missing_evidence:
        observation["missing_evidence"] = result.missing_evidence

    if result.recommended_followups:
        observation["suggested_next_actions"] = result.recommended_followups[:5]

    if result.possible_hypotheses:
        observation["working_hypotheses"] = result.possible_hypotheses

    # 如果状态变为终端，提示
    if result.status in ("no_data", "error"):
        observation["hint"] = "当前 action 未返回有效数据，考虑回退或切换到其他实体。"

    return observation
