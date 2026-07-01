from __future__ import annotations

import asyncio
import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from nekoclaw.tools import FunctionTool, ToolContext


ACTION_BASE_URL = os.environ.get("ORDER_DELAY_ACTION_BASE_URL", "http://action-service:8000").rstrip("/")


def _post_json(path: str, payload: dict[str, Any]) -> str:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        f"{ACTION_BASE_URL}{path}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=60) as response:
            return response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return json.dumps({"error": f"http {exc.code}", "detail": detail}, ensure_ascii=False)
    except URLError as exc:
        return json.dumps({"error": "connection_error", "detail": str(exc.reason)}, ensure_ascii=False)


async def _build_order_delay_graph(input_data: dict[str, Any], ctx: ToolContext) -> str:
    payload = {
        "task_id": int(input_data["task_id"]),
        "order_code": input_data.get("order_code"),
    }
    return await asyncio.to_thread(_post_json, "/graphs/order-delay/build", payload)


async def _query_order_delay_graph(input_data: dict[str, Any], ctx: ToolContext) -> str:
    payload = {
        "task_id": int(input_data["task_id"]),
        "order_code": input_data.get("order_code"),
    }
    return await asyncio.to_thread(_post_json, "/graphs/order-delay/query", payload)


async def _analyze_order_delay_question(input_data: dict[str, Any], ctx: ToolContext) -> str:
    payload = {
        "question": input_data["question"],
        "task_id": int(input_data["task_id"]),
        "order_code": input_data.get("order_code"),
    }
    return await asyncio.to_thread(_post_json, "/agent/order-delay/analyze", payload)


async def _start_order_delay_rca_session(input_data: dict[str, Any], ctx: ToolContext) -> str:
    payload = {
        "question": input_data["question"],
        "task_id": int(input_data["task_id"]),
        "order_code": input_data.get("order_code"),
    }
    return await asyncio.to_thread(_post_json, "/agent/order-delay/sessions", payload)


async def _run_order_delay_rca_step(input_data: dict[str, Any], ctx: ToolContext) -> str:
    payload = {
        "session_id": input_data["session_id"],
        "action": input_data.get("action"),
    }
    return await asyncio.to_thread(_post_json, "/agent/order-delay/sessions/step", payload)


def _session_action_tool(action_name: str):
    async def _execute(input_data: dict[str, Any], ctx: ToolContext) -> str:
        payload = {"session_id": input_data["session_id"], "action": action_name}
        return await asyncio.to_thread(_post_json, "/agent/order-delay/sessions/step", payload)

    return _execute


def register_tools() -> list[FunctionTool]:
    task_order_schema = {
        "type": "object",
        "properties": {
            "task_id": {
                "type": "integer",
                "description": "Scheduling task id, for example 2063858363246186496.",
            },
            "order_code": {
                "type": "string",
                "description": "Optional original order code, for example O_1780628138832.",
            },
        },
        "required": ["task_id"],
    }
    analysis_schema = {
        "type": "object",
        "properties": {
            **task_order_schema["properties"],
            "question": {
                "type": "string",
                "description": "The user's root cause analysis question.",
            },
        },
        "required": ["question", "task_id"],
    }
    session_schema = {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "description": "RCA state-machine session id returned by start_order_delay_rca_session.",
            },
        },
        "required": ["session_id"],
    }
    session_step_schema = {
        "type": "object",
        "properties": {
            **session_schema["properties"],
            "action": {
                "type": "string",
                "description": "Optional action name. Omit it to run the state machine's next expected action.",
            },
        },
        "required": ["session_id"],
    }
    fine_grained_actions = [
        ("inspect_existing_graph", "Check whether the requested KG scope exists in Neo4j."),
        ("get_task_delay_cost", "Read Task -> CostResult delay-cost evidence."),
        ("find_delay_cost_orders", "Find orders affected by delay cost under the current task."),
        ("trace_delay_order_items", "Trace affected delay-cost orders to item demand nodes."),
        ("inspect_item_supply", "Inspect inventory, demand, and produced quantity for affected items."),
        ("inspect_item_production", "Inspect production results connected to affected items."),
        ("inspect_item_resources", "Inspect machines and tools connected to affected items."),
        ("inspect_related_logs", "Inspect business logs connected to affected items."),
        ("synthesize_root_cause", "Synthesize saved session state into the final root-cause answer."),
    ]
    tools = [
        FunctionTool(
            name="start_order_delay_rca_session",
            description="Start a stateful order-delay RCA session. Use this before calling fine-grained KG tools.",
            input_schema=analysis_schema,
            execute_fn=_start_order_delay_rca_session,
        ),
        FunctionTool(
            name="run_order_delay_rca_step",
            description="Run the next expected RCA state-machine action, or a requested action if it matches the current state.",
            input_schema=session_step_schema,
            execute_fn=_run_order_delay_rca_step,
        ),
    ]
    for action_name, description in fine_grained_actions:
        tools.append(
            FunctionTool(
                name=action_name,
                description=description,
                input_schema=session_schema,
                execute_fn=_session_action_tool(action_name),
            )
        )
    tools.extend(
        [
            FunctionTool(
                name="build_order_delay_graph",
                description="Build or refresh the Neo4j evidence graph. Use only for demo preparation or data refresh, not normal RCA.",
                input_schema=task_order_schema,
                execute_fn=_build_order_delay_graph,
            ),
            FunctionTool(
                name="query_order_delay_graph",
                description="Fallback full-graph evidence query. Prefer fine-grained state-machine tools for RCA.",
                input_schema=task_order_schema,
                execute_fn=_query_order_delay_graph,
            ),
            FunctionTool(
                name="analyze_order_delay_question",
                description="Convenience wrapper that runs all RCA state-machine steps. Prefer fine-grained tools when demonstrating ReAct.",
                input_schema=analysis_schema,
                execute_fn=_analyze_order_delay_question,
            ),
        ]
    )
    return tools
