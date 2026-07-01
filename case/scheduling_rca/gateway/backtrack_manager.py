"""回退管理器：维护 focus_stack，支持路径回退。"""

from __future__ import annotations

from ..ontology.action_schemas import EntityRef
from ..state.rca_state import RCAState
from ..state import focus_stack as fs


def backtrack(state: RCAState, mode: str = "parent") -> dict[str, Any]:
    """回退到上一个焦点或根实体。

    Args:
        mode: "parent" — 回退到栈顶（上一级）
              "root" — 回退到任务根实体
              "frontier" — 从 frontier 中选下一个候选
    """
    from_entity = state.current_entity

    if mode == "root":
        entity = fs.back_to_root(state)
        if entity:
            return _backtrack_result(state, from_entity, entity, "已回退到根实体。")

    if mode == "frontier" and state.frontier_entities:
        from ..state.frontier import consume_frontier_entity, get_top_frontier
        top = get_top_frontier(state, 1)
        if top:
            entity = consume_frontier_entity(state, top[0].id)
            if entity:
                state.current_entity = entity
                return _backtrack_result(state, from_entity, entity, "切换到 frontier 中的下一个候选实体。")

    # 默认：回退到 parent
    if state.current_entity:
        state.exhausted_entities.add(state.current_entity.id)
    entity = fs.pop_focus(state)
    if entity:
        return _backtrack_result(state, from_entity, entity, "已从当前实体回退到上一级。")

    return {
        "current_entity": None,
        "observation": "无法回退：focus_stack 为空。当前路径可能是唯一的推理入口。",
    }


def _backtrack_result(
    state: RCAState,
    from_entity: EntityRef | None,
    to_entity: EntityRef,
    reason: str,
) -> dict[str, Any]:
    """构建回退结果的返回结构。"""
    from_id = from_entity.id if from_entity else "unknown"
    return {
        "current_entity": {
            "id": to_entity.id,
            "type": to_entity.type,
            "label": to_entity.label,
        },
        "observation": f"已从 {from_id} 回退到 {to_entity.id}。{reason}",
        "from_entity_id": from_id,
        "to_entity_id": to_entity.id,
        "backtrack_reason": reason,
    }


def should_auto_backtrack(state: RCAState, max_no_data_steps: int = 3) -> bool:
    """自动判断是否应该回退。

    触发条件：
    1. 当前实体所有已注册 action 都已执行
    2. 连续多次 no_data
    3. focus_stack 非空
    """
    if not state.focus_stack:
        return False

    # 检查最近 N 步是否都返回 no_data
    recent_no_data = sum(
        1 for obs in state.recent_observations[-max_no_data_steps:]
        if "未找到" in obs or "no_data" in obs.lower()
    )
    if recent_no_data >= max_no_data_steps:
        return True

    return False
