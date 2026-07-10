"""Session 元工具：start_rca_session, diagnose_session_state。"""

from __future__ import annotations

import json
from uuid import uuid4

from ..gateway.entity_resolver import resolve_initial_entity, classify_question_intent
from ..gateway.context_builder import build_current_context
from ..ontology.ontology_service import get_actions_for_entity
from ..state.rca_state import RCAState
from ..state.state_store import SESSION_STORE, save_session


def handle_start_rca_session(input_data: dict) -> str:
    """创建 RCA session，解析用户问题，定位初始实体。"""
    question = input_data.get("question", "")
    task_id = input_data.get("task_id")
    order_code = input_data.get("order_code")
    item_code = input_data.get("item_code")
    machine_code = input_data.get("machine_code")
    tool_code = input_data.get("tool_code")

    params = {
        "task_id": task_id,
        "order_code": order_code,
        "item_code": item_code,
        "machine_code": machine_code,
        "tool_code": tool_code,
    }

    # 解析初始实体
    initial_entity = resolve_initial_entity(question, params)
    intent = classify_question_intent(question)

    # 创建 session
    session_id = f"rca_{uuid4().hex[:12]}"
    graph_id = f"scheduling-rca:{task_id or 'unknown'}:all"

    state = RCAState(
        session_id=session_id,
        task_id=int(task_id) if task_id else None,
        question=question,
        question_intent=intent,
        graph_id=graph_id,
        current_entity=initial_entity,
    )
    save_session(state)

    available_actions = get_actions_for_entity(initial_entity.type)

    guidance = _get_guidance(intent)
    guidance.append("先确认图谱是否已构建，再根据成本/订单/物料证据渐进分析。")
    guidance.append("不要默认将订单欠交作为根因。")

    return json.dumps({
        "session_id": session_id,
        "question_intent": intent,
        "current_entity": {
            "type": initial_entity.type,
            "id": initial_entity.id,
            "label": initial_entity.label,
        },
        "available_actions": [a.name for a in available_actions],
        "action_descriptions": {a.name: a.description for a in available_actions},
        "guidance": guidance,
    }, ensure_ascii=False)


def _get_guidance(intent: str) -> list[str]:
    guidance_map = {
        "delay_rca": [
            "先确认 delay_cost 是否存在，再分析原因。",
            "不要默认将订单欠交作为根因。",
            "如果 delay_cost = 0，考虑诊断成本映射。",
        ],
        "cost_rca": [
            "先确认各成本项占比，定位主要成本驱动项。",
            "成本异常信号不等于根因，必须向下游追溯。",
        ],
        "material_rca": [
            "先检查物料库存和 BOM 输入物料。",
            "结合订单需求和任务产出判断短缺。",
        ],
        "production_rca": [
            "先检查物料在当前任务中是否有生产产出。",
            "对比历史任务产出差异。",
        ],
        "resource_rca": [
            "先检查机器负载和工装使用情况。",
            "检查是否有机器绑定缺失。",
        ],
    }
    return guidance_map.get(intent, ["按当前实体可用 action 逐步探索。"])


def handle_diagnose_session_state(input_data: dict) -> str:
    """返回当前 session 的详细状态，用于调试。"""
    session_id = input_data.get("session_id", "")
    if session_id not in SESSION_STORE:
        return json.dumps({"error": f"unknown session: {session_id}"})

    state = SESSION_STORE[session_id]
    return json.dumps({
        "session_id": state.session_id,
        "question": state.question,
        "question_intent": state.question_intent,
        "current_entity_id": state.current_entity.id if state.current_entity else None,
        "current_entity_type": state.current_entity.type if state.current_entity else None,
        "step_count": state.step_count,
        "visited_entities_count": len(state.visited_entities),
        "visited_edges_count": len(state.visited_edges),
        "frontier_count": len(state.frontier_entities),
        "exhausted_count": len(state.exhausted_entities),
        "evidence_count": len(state.evidence),
        "hypotheses_count": len(state.hypotheses),
        "focus_depth": len(state.focus_stack),
        "recent_observations": state.recent_observations[-3:],
        "action_history": [h.get("action_name") for h in state.action_history[-10:]],
    }, ensure_ascii=False)
