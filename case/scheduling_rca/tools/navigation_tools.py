"""Navigation 元工具：jump_to_entity, backtrack_focus。"""

from __future__ import annotations

import json

from ..gateway.backtrack_manager import backtrack
from ..ontology.ontology_service import get_actions_for_entity
from ..state.state_store import SESSION_STORE


def handle_jump_to_entity(input_data: dict) -> str:
    """将当前推理焦点切换到一个已发现的实体。

    限制：只能跳转到 visited_entities 或 frontier_entities 中的实体。
    """
    session_id = input_data.get("session_id", "")
    entity_id = input_data.get("entity_id", "")

    if session_id not in SESSION_STORE:
        return json.dumps({"error": f"unknown session: {session_id}"})

    state = SESSION_STORE[session_id]

    # 查找目标实体
    target = state.visited_entities.get(entity_id)
    if target is None:
        # 在 frontier 中找
        for e in state.frontier_entities:
            if e.id == entity_id:
                target = e
                break

    if target is None:
        return json.dumps({
            "error": f"实体 {entity_id} 不在已访问实体或前沿实体中。",
            "available_entity_ids": (
                list(state.visited_entities.keys())[:10] +
                [e.id for e in state.frontier_entities[:5]]
            ),
        })

    # 执行跳转
    state.focus_stack.append(state.current_entity)
    state.current_entity = target

    available_actions = get_actions_for_entity(target.type)

    return json.dumps({
        "current_entity": {
            "type": target.type,
            "id": target.id,
            "label": target.label,
        },
        "available_actions": [a.name for a in available_actions],
        "action_descriptions": {a.name: a.description for a in available_actions},
        "observation": f"已切换到实体 {target.id}（{target.type}）。",
    }, ensure_ascii=False)


def handle_backtrack_focus(input_data: dict) -> str:
    """回退到上一个焦点实体或根实体。

    mode: "parent" (默认) | "root" | "frontier"
    """
    session_id = input_data.get("session_id", "")
    mode = input_data.get("mode", "parent")

    if session_id not in SESSION_STORE:
        return json.dumps({"error": f"unknown session: {session_id}"})

    state = SESSION_STORE[session_id]
    result = backtrack(state, mode)

    # 回退后获取新当前实体的可用 action
    if state.current_entity:
        available_actions = get_actions_for_entity(state.current_entity.type)
        result["available_actions"] = [a.name for a in available_actions]
        result["action_descriptions"] = {a.name: a.description for a in available_actions}

    return json.dumps(result, ensure_ascii=False)
