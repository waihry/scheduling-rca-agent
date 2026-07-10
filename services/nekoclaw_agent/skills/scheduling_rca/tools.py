"""Scheduling RCA Skill — NekoClaw tool registration adapter.

This file is loaded inside the NekoClaw container. It does NOT import the RCA framework
directly (no Neo4j/SQLite access). Instead, it calls the action-service HTTP API.

Pattern matches the existing order_delay_rca/tools.py for consistency.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from nekoclaw.tools import FunctionTool, ToolContext


ACTION_BASE_URL = os.environ.get(
    "SCHEDULING_RCA_ACTION_BASE_URL",
    os.environ.get("ORDER_DELAY_ACTION_BASE_URL", "http://action-service:8000"),
).rstrip("/")


def _post_json(path: str, payload: dict[str, Any]) -> str:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        f"{ACTION_BASE_URL}{path}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=120) as response:
            return response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return json.dumps({"error": f"http {exc.code}", "detail": detail}, ensure_ascii=False)
    except URLError as exc:
        return json.dumps({"error": "connection_error", "detail": str(exc.reason)}, ensure_ascii=False)


def _get_json(path: str) -> str:
    request = Request(
        f"{ACTION_BASE_URL}{path}",
        headers={"Content-Type": "application/json"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=60) as response:
            return response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return json.dumps({"error": f"http {exc.code}", "detail": detail}, ensure_ascii=False)
    except URLError as exc:
        return json.dumps({"error": "connection_error", "detail": str(exc.reason)}, ensure_ascii=False)


def _loads_dict(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _compact_json(raw: str, *, mode: str) -> str:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return raw[:8000]
    if not isinstance(data, dict):
        return raw[:8000]

    if data.get("error"):
        return json.dumps(data, ensure_ascii=False)[:8000]

    if mode == "session":
        context = data.get("context") if isinstance(data.get("context"), dict) else {}
        return json.dumps({
            "session_id": data.get("session_id"),
            "graph_id": data.get("graph_id"),
            "state": data.get("state"),
            "current_entity_type": context.get("current_entity_type"),
            "current_entity_id": context.get("current_entity_id"),
            "step_count": context.get("step_count"),
            "next_actions": data.get("next_actions", []),
            "available_actions": data.get("available_actions", []),
            "answer_goal": data.get("answer_goal") or context.get("answer_goal"),
            "action_guidance": data.get("action_guidance") or context.get("action_guidance"),
            "stop_guidance": data.get("stop_guidance") or context.get("stop_guidance"),
            "cause_tree_summary": data.get("cause_tree_summary") or context.get("cause_tree_summary"),
            "executed_actions_on_current_entity": data.get("executed_actions_on_current_entity", []),
            "blocked_repeat_actions": data.get("blocked_repeat_actions", []),
            "force_turn": data.get("force_turn"),
            "goal_satisfied": data.get("goal_satisfied", False),
            "observation": data.get("observation") or context.get("observation"),
            "anomaly_signals": data.get("anomaly_signals", []),
            "discovered_entities": data.get("discovered_entities", []),
        }, ensure_ascii=False)

    if mode == "action":
        context = data.get("context") if isinstance(data.get("context"), dict) else {}
        return json.dumps({
            "session_id": data.get("session_id"),
            "graph_id": data.get("graph_id"),
            "state": data.get("state"),
            "current_entity_type": context.get("current_entity_type"),
            "current_entity_id": context.get("current_entity_id"),
            "step_count": context.get("step_count"),
            "observation": data.get("observation") or context.get("observation"),
            "next_actions": data.get("next_actions", []),
            "available_actions": data.get("available_actions", []),
            "answer_goal": data.get("answer_goal") or context.get("answer_goal"),
            "action_guidance": data.get("action_guidance") or context.get("action_guidance"),
            "stop_guidance": data.get("stop_guidance") or context.get("stop_guidance"),
            "cause_tree_summary": data.get("cause_tree_summary") or context.get("cause_tree_summary"),
            "executed_actions_on_current_entity": data.get("executed_actions_on_current_entity", []),
            "blocked_repeat_actions": data.get("blocked_repeat_actions", []),
            "repeat_blocked": data.get("repeat_blocked", False),
            "must_not_retry_same_action": data.get("must_not_retry_same_action", False),
            "repeat_block_count": data.get("repeat_block_count", 0),
            "force_turn": data.get("force_turn"),
            "goal_satisfied": data.get("goal_satisfied", False),
            "anomaly_signals": data.get("anomaly_signals", []),
            "discovered_entities": data.get("discovered_entities", []),
        }, ensure_ascii=False)

    if mode == "synthesis":
        return json.dumps({
            "forced_synthesis": data.get("forced_synthesis", False),
            "session_id": data.get("session_id"),
            "final_answer": data.get("final_answer"),
            "answer_goal_type": data.get("answer_goal_type"),
            "possible_root_causes": data.get("possible_root_causes", []),
            "recommendations": data.get("recommendations", []),
            "structured_recommendations": data.get("structured_recommendations", []),
            "recommendation_evidence": data.get("recommendation_evidence", []),
            "insufficient_evidence": data.get("insufficient_evidence", []),
            "evidence_ids": data.get("evidence_ids", []),
            "action_response": data.get("action_response"),
        }, ensure_ascii=False)

    return raw[:8000]


# ═══════════════════════════════════════════════════════════════
# Meta-tool handlers — each calls the corresponding action-service endpoint
# ═══════════════════════════════════════════════════════════════


async def _start_rca_session(input_data: dict[str, Any], ctx: ToolContext) -> str:
    payload = {
        "question": input_data["question"],
        "task_id": input_data.get("task_id"),
        "order_code": input_data.get("order_code"),
        "item_code": input_data.get("item_code"),
        "machine_code": input_data.get("machine_code"),
        "tool_code": input_data.get("tool_code"),
    }
    raw = await asyncio.to_thread(_post_json, "/agent/rca/sessions", payload)
    return _compact_json(raw, mode="session")


async def _get_current_context(input_data: dict[str, Any], ctx: ToolContext) -> str:
    session_id = input_data["session_id"]
    raw = await asyncio.to_thread(_get_json, f"/agent/rca/sessions/{session_id}")
    return _compact_json(raw, mode="session")


async def _execute_entity_action(input_data: dict[str, Any], ctx: ToolContext) -> str:
    session_id = input_data["session_id"]
    payload = {
        "session_id": session_id,
        "action_name": input_data["action_name"],
        "arguments": input_data.get("arguments", {}),
    }
    raw = await asyncio.to_thread(_post_json, f"/agent/rca/sessions/{session_id}/actions", payload)
    action_data = _loads_dict(raw)
    if action_data.get("force_turn") == "synthesize_current_evidence" or action_data.get("goal_satisfied") is True:
        synth_raw = await asyncio.to_thread(_post_json, f"/agent/rca/sessions/{session_id}/synthesize", {})
        synth_data = _loads_dict(synth_raw)
        if synth_data and not synth_data.get("error"):
            synth_data["forced_synthesis"] = True
            synth_data["session_id"] = session_id
            synth_data["action_response"] = {
                "state": action_data.get("state"),
                "observation": action_data.get("observation"),
                "goal_satisfied_reason": action_data.get("goal_satisfied_reason"),
                "stop_guidance": action_data.get("stop_guidance"),
            }
            return _compact_json(json.dumps(synth_data, ensure_ascii=False), mode="synthesis")
    return _compact_json(raw, mode="action")


async def _jump_to_entity(input_data: dict[str, Any], ctx: ToolContext) -> str:
    session_id = input_data["session_id"]
    payload = {
        "session_id": session_id,
        "entity_id": input_data["entity_id"],
    }
    raw = await asyncio.to_thread(_post_json, f"/agent/rca/sessions/{session_id}/jump", payload)
    return _compact_json(raw, mode="session")


async def _backtrack_focus(input_data: dict[str, Any], ctx: ToolContext) -> str:
    session_id = input_data["session_id"]
    payload = {
        "session_id": session_id,
        "mode": input_data.get("mode", "parent"),
    }
    raw = await asyncio.to_thread(_post_json, f"/agent/rca/sessions/{session_id}/backtrack", payload)
    return _compact_json(raw, mode="session")


async def _get_reasoning_graph(input_data: dict[str, Any], ctx: ToolContext) -> str:
    session_id = input_data["session_id"]
    return await asyncio.to_thread(_get_json, f"/agent/rca/sessions/{session_id}/graph")


async def _synthesize_current_evidence(input_data: dict[str, Any], ctx: ToolContext) -> str:
    session_id = input_data["session_id"]
    raw = await asyncio.to_thread(_post_json, f"/agent/rca/sessions/{session_id}/synthesize", {})
    return _compact_json(raw, mode="synthesis")


# ═══════════════════════════════════════════════════════════════
# Tool registration — NekoClaw entry point
# ═══════════════════════════════════════════════════════════════


def register_tools() -> list[FunctionTool]:
    session_schema = {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "description": "RCA 会话 ID，由 start_rca_session 返回。",
            },
        },
        "required": ["session_id"],
    }

    tools: list[FunctionTool] = [
        # 1. start_rca_session
        FunctionTool(
            name="start_rca_session",
            description="创建一次 RCA 会话。传入用户问题，返回 session_id 和初始实体的可用 action。这是所有 RCA 分析的入口，必须在调用其他 RCA 工具之前先调用。",
            input_schema={
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "用户的根因分析问题。例如：'任务 2063858363246186496 是否存在延误成本，原因是什么？'",
                    },
                    "task_id": {
                        "type": "integer",
                        "description": "排程任务 ID。如果用户问题中提到了具体的 task_id，填入此处。",
                    },
                    "order_code": {
                        "type": "string",
                        "description": "可选。原始订单号。",
                    },
                    "item_code": {
                        "type": "string",
                        "description": "可选。物料编码。",
                    },
                    "machine_code": {
                        "type": "string",
                        "description": "可选。机器编码。",
                    },
                    "tool_code": {
                        "type": "string",
                        "description": "可选。工装编码。",
                    },
                },
                "required": ["question"],
            },
            execute_fn=_start_rca_session,
        ),

        # 2. get_current_context
        FunctionTool(
            name="get_current_context",
            description="返回当前推理上下文：当前实体、已知事实、最近 observation、前沿实体、可用 action 列表。在每个推理步骤开始前调用，了解当前可用的操作。",
            input_schema=session_schema,
            execute_fn=_get_current_context,
        ),

        # 3. execute_entity_action
        FunctionTool(
            name="execute_entity_action",
            description="执行一个实体 action。只能执行 current_entity 对应类型的可用 action。每次只选择一个 action，根据返回的 observation 决定下一步。如果 action 不可用，后端会返回 rejected。",
            input_schema={
                "type": "object",
                "properties": {
                    "session_id": {
                        "type": "string",
                        "description": "RCA 会话 ID。",
                    },
                    "action_name": {
                        "type": "string",
                        "description": "要执行的 action 名称。必须来自 get_current_context 返回的 available_actions。",
                    },
                    "arguments": {
                        "type": "object",
                        "description": "可选。action 的参数。大部分 action 不需要参数。",
                    },
                },
                "required": ["session_id", "action_name"],
            },
            execute_fn=_execute_entity_action,
        ),

        # 4. jump_to_entity
        FunctionTool(
            name="jump_to_entity",
            description="将当前推理焦点切换到已发现的实体。只能跳转到已访问或前沿实体。当你发现一个更有价值的实体需要深入调查时使用。",
            input_schema={
                "type": "object",
                "properties": {
                    "session_id": {
                        "type": "string",
                        "description": "RCA 会话 ID。",
                    },
                    "entity_id": {
                        "type": "string",
                        "description": "目标实体 ID。例如 'order:O_1780628138832' 或 'item:item_393'。",
                    },
                },
                "required": ["session_id", "entity_id"],
            },
            execute_fn=_jump_to_entity,
        ),

        # 5. backtrack_focus
        FunctionTool(
            name="backtrack_focus",
            description="回退到上一个焦点实体。当当前路径无证据、无可用 action 或假设走不通时使用。mode='parent' 回退到上一级，mode='root' 回退到根实体，mode='frontier' 切换到下一个候选。",
            input_schema={
                "type": "object",
                "properties": {
                    "session_id": {
                        "type": "string",
                        "description": "RCA 会话 ID。",
                    },
                    "mode": {
                        "type": "string",
                        "description": "回退模式：'parent'（回退到上一级）、'root'（回退到根）、'frontier'（切换到候选）。",
                        "enum": ["parent", "root", "frontier"],
                    },
                },
                "required": ["session_id"],
            },
            execute_fn=_backtrack_focus,
        ),

        # 6. get_reasoning_graph
        FunctionTool(
            name="get_reasoning_graph",
            description="获取当前 RCA 推理链路的完整图谱数据：实体节点、关系边、推理步骤和证据。在需要前端可视化推理链路时调用。",
            input_schema=session_schema,
            execute_fn=_get_reasoning_graph,
        ),

        # 7. synthesize_current_evidence
        FunctionTool(
            name="synthesize_current_evidence",
            description="基于当前 session 已收集的所有 evidence 生成四段式 RCA 结论。不会查询新数据，不会补充未验证事实。在证据链完整后调用，输出：问题理解、推理过程、可能根因、处理建议。",
            input_schema=session_schema,
            execute_fn=_synthesize_current_evidence,
        ),

    ]

    return tools
