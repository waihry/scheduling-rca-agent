from __future__ import annotations

from contextlib import asynccontextmanager
import os
import json
import math
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException

from .config import Settings, load_settings
from .graph_builder import OrderDelayGraphBuilder as SchedulingGraphBuilder
from .neko_gateway_client import NekoGatewayError, run_neko_chat
from .neo4j_client import Neo4jGraphStore
from .ontology import OntologyRepository
from .rca_analyzer import SchedulingRcaAnalyzer
from .mysql_repository import MySQLRepository
from .actions.registry import build_default_registry
from .agent_runtime.runtime import LlmActionAgentRuntime
from .agent_runtime.schemas import CreateSessionRequest as LlmRcaSessionRequest
from pydantic import BaseModel, Field


# ── 新 RCA API 的请求模型 ──

class StartRcaRequest(BaseModel):
    question: str = Field(..., description="用户根因分析问题。")
    task_id: int | str | None = Field(None, description="排程任务 ID。")
    order_code: str | None = Field(None)
    item_code: str | None = Field(None)
    machine_code: str | None = Field(None)
    tool_code: str | None = Field(None)


class BuildRcaGraphRequest(BaseModel):
    task_id: int | str | None = Field(None)
    order_code: str | None = Field(None)


class RcaActionRequest(BaseModel):
    session_id: str
    action_name: str
    arguments: dict[str, object] = Field(default_factory=dict)


class RcaJumpRequest(BaseModel):
    session_id: str
    entity_id: str


class RcaBacktrackRequest(BaseModel):
    session_id: str
    mode: str = "parent"


class NekoRcaResponse(BaseModel):
    session_id: str
    graph_id: str
    status: str
    answer: str
    steps: list[dict[str, object]]
    state: dict[str, object] = Field(default_factory=dict)
    action_catalog: list[dict[str, object]] = Field(default_factory=list)
    reasoning_graph: dict[str, object] = Field(default_factory=dict)
    context: dict[str, object]
    summary: dict[str, object]


class AppState:
    settings: Settings
    ontology: OntologyRepository
    repo: MySQLRepository
    graph_store: Neo4jGraphStore
    builder: SchedulingGraphBuilder
    rca_analyzer: SchedulingRcaAnalyzer
    action_agent: LlmActionAgentRuntime


state = AppState()


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.settings = load_settings()
    state.ontology = OntologyRepository(state.settings.ontology_resources_path, state.settings.ontology_sql_path)
    state.repo = MySQLRepository(state.settings, state.ontology)
    state.graph_store = Neo4jGraphStore(
        state.settings.neo4j_uri,
        state.settings.neo4j_user,
        state.settings.neo4j_password,
    )
    state.graph_store.verify()
    state.builder = SchedulingGraphBuilder(state.settings, state.repo, state.graph_store)

    # 初始化新 RCA 框架
    from pathlib import Path
    import os as _os
    sql_bindings_path = Path(_os.environ.get(
        "RCA_SQL_BINDINGS_PATH",
        "/app/case/scheduling_rca/sql/sql_bindings.json",
    ))
    state.rca_analyzer = SchedulingRcaAnalyzer(
        state.graph_store,
        state.repo,
        sql_bindings_path,
    )
    state.action_agent = LlmActionAgentRuntime(build_default_registry(state.graph_store))

    yield
    state.graph_store.close()


app = FastAPI(
    title="Scheduling RCA Action Service",
    version="0.2.0",
    lifespan=lifespan,
)


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "database": {
            "driver": "mysql",
            "host": state.settings.mysql_host,
            "port": state.settings.mysql_port,
            "name": state.settings.mysql_database,
        },
        "neo4j_uri": state.settings.neo4j_uri,
    }


@app.get("/ontology/actions")
def list_actions() -> dict[str, object]:
    return {"actions": state.ontology.list_actions()}


@app.get("/agent/rca/actions/catalog")
def list_llm_action_catalog() -> dict[str, object]:
    """List neutral KG action capabilities available to the LLM Action Agent."""
    return {"actions": state.action_agent.registry.catalog()}


# ═══════════════════════════════════════════════════════════════
# 新 Scheduling RCA API（通用框架）
# ═══════════════════════════════════════════════════════════════


def _require_task_id(value: int | str | None) -> int:
    if value is None or value == "":
        raise HTTPException(status_code=400, detail="task_id is required")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="task_id must be a numeric id") from exc


@app.post("/agent/rca/graph/build")
def build_rca_graph(request: BuildRcaGraphRequest):
    """Build or rebuild the task knowledge graph explicitly."""
    try:
        task_id = _require_task_id(request.task_id)
        return state.builder.build(task_id, request.order_code)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to build RCA graph: {exc}") from exc


@app.post("/agent/rca/llm/sessions")
def create_llm_rca_session(request: LlmRcaSessionRequest):
    """Create an LLM-driven RCA session. Backend only initializes memory and start entity."""
    try:
        return state.action_agent.create_session(request)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/agent/rca/llm/sessions/{session_id}")
def get_llm_rca_session(session_id: str):
    """Read the full LLM RCA working memory/session state."""
    try:
        return state.action_agent.get_session(session_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/agent/rca/llm/sessions/{session_id}/run")
def run_llm_rca_session(session_id: str, max_steps: int = 10):
    """Run the LLM-driven Action Agent until it answers, fails, or reaches max steps."""
    try:
        return state.action_agent.run(session_id, max_steps=max(1, max_steps))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/agent/rca/llm/run")
def run_llm_rca_once(request: LlmRcaSessionRequest):
    """Create and run one LLM-driven RCA session."""
    try:
        return state.action_agent.run_once(request)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/agent/rca/sessions")
def start_rca_session(request: StartRcaRequest):
    """创建通用 RCA 会话。"""
    try:
        task_id = _require_task_id(request.task_id)
        return state.rca_analyzer.start_session(
            request.question,
            task_id,
            request.order_code,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/agent/rca/sessions/{session_id}")
def get_rca_session(session_id: str):
    """获取 RCA 会话当前上下文。"""
    try:
        return state.rca_analyzer.get_session(session_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/agent/rca/sessions/{session_id}/actions")
def execute_rca_action(session_id: str, request: RcaActionRequest):
    """执行一个实体 action。"""
    try:
        return state.rca_analyzer.run_next_step(session_id, request.action_name, request.arguments)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/agent/rca/sessions/{session_id}/jump")
def jump_rca_entity(session_id: str, request: RcaJumpRequest):
    """跳转到已发现的实体。"""
    try:
        return state.rca_analyzer.jump_to_entity(session_id, request.entity_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/agent/rca/sessions/{session_id}/backtrack")
def backtrack_rca(session_id: str, request: RcaBacktrackRequest):
    """回退推理焦点。"""
    try:
        return state.rca_analyzer.backtrack(session_id, request.mode)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/agent/rca/sessions/{session_id}/graph")
def get_rca_reasoning_graph(session_id: str):
    """获取当前推理链路图谱数据（供前端可视化）。"""
    try:
        return state.rca_analyzer.get_reasoning_graph(session_id)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/agent/rca/sessions/{session_id}/synthesize")
def synthesize_rca(session_id: str):
    """基于已收集 evidence 生成 RCA 结论。"""
    try:
        return state.rca_analyzer.synthesize(session_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/agent/neko/rca/analyze", response_model=NekoRcaResponse)
async def analyze_with_neko(request: StartRcaRequest) -> NekoRcaResponse:
    """Run RCA through NekoClaw. NekoClaw decides each action; action-service only exposes tools."""
    task_id = _require_task_id(request.task_id)
    gateway_url = os.environ.get("NEKOCLAW_GATEWAY_URL", "ws://nekoclaw-agent:18789")
    gateway_token = os.environ.get("NEKOCLAW_GW_TOKEN", "demo-token")
    session_key = f"scheduling-rca-{task_id}-{uuid4().hex[:8]}"
    try:
        graph_id = SchedulingGraphBuilder.graph_id(task_id, None)
        nodes, _ = state.graph_store.read_graph(graph_id)
        if not nodes:
            raise HTTPException(status_code=400, detail="Knowledge graph not found. Build it before running RCA analysis.")
        rca_session = state.rca_analyzer.start_session(request.question, task_id, request.order_code)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to initialize RCA session: {exc}") from exc

    rca_session_id = str(rca_session.get("session_id") or "")
    message = _build_neko_rca_message(request.question, task_id, request.order_code, rca_session_id)

    timeout_seconds = int(os.environ.get("NEKOCLAW_RCA_TIMEOUT_SECONDS", "240"))
    try:
        result = await _run_neko_until_synthesized(
            url=gateway_url,
            token=gateway_token,
            message=message,
            session_key=session_key,
            timeout_seconds=timeout_seconds,
            task_id=task_id,
            initial_rca_session_id=rca_session_id,
        )
    except NekoGatewayError as first_exc:
        retry_message = _build_neko_retry_message(request.question, task_id, request.order_code, str(first_exc), rca_session_id)
        try:
            result = await _run_neko_until_synthesized(
                url=gateway_url,
                token=gateway_token,
                message=retry_message,
                session_key=session_key,
                timeout_seconds=timeout_seconds,
                task_id=task_id,
                initial_rca_session_id=rca_session_id,
            )
        except NekoGatewayError as second_exc:
            result = _run_backend_rca_fallback(
                rca_session_id=rca_session_id,
                task_id=task_id,
                reason=str(second_exc),
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to call NekoClaw gateway: {exc}") from exc

    steps = result.get("steps_override") or _neko_events_to_steps(result.get("events", []))
    synthesis_payload = _full_synthesis_payload(rca_session_id, result)
    answer = str(synthesis_payload.get("final_answer") or "") or str(result.get("answer") or "")
    if not answer:
        answer = _fallback_answer_from_tool_steps(steps)
    decision_maker = str(result.get("decision_maker") or "nekoclaw-agent")
    reasoning_graph = _safe_get_reasoning_graph(rca_session_id)
    goal_completion = _safe_goal_completion(rca_session_id)
    rca_session_snapshot = _safe_get_rca_session(rca_session_id)
    frontend_state = _build_frontend_state(
        rca_session_id=rca_session_id,
        task_id=task_id,
        steps=steps,
        synthesis_payload=synthesis_payload,
        reasoning_graph=reasoning_graph,
        status="COMPLETED",
        goal_completion=goal_completion,
        rca_session_snapshot=rca_session_snapshot,
    )
    return NekoRcaResponse(
        session_id=str(result.get("run_id") or session_key),
        graph_id=f"scheduling-rca:{task_id}:all",
        status="COMPLETED",
        answer=answer,
        steps=steps,
        state=frontend_state,
        action_catalog=state.action_agent.registry.catalog(),
        reasoning_graph=reasoning_graph,
        context={
            "task_id": task_id,
            "session_key": session_key,
            "decision_maker": decision_maker,
            "fallback_used": bool(result.get("fallback_used")),
            "fallback_reason": result.get("fallback_reason"),
            "rca_session_id": rca_session_id,
            "answer_goal": goal_completion.get("answer_goal") or _nested_get(rca_session_snapshot, "context", "answer_goal"),
            "stop_guidance": goal_completion,
            "recommendation_count": len(synthesis_payload.get("structured_recommendations", []) or []),
        },
        summary={
            "task_id": task_id,
            "step_count": len(steps),
            "agent_step_count": len(steps),
            "decision_maker": decision_maker,
            "tool_call_count": int(result.get("tool_call_count") or 0),
            "rca_tool_call_count": int(result.get("rca_tool_call_count") or 0),
            "fallback_used": bool(result.get("fallback_used")),
            "delay_cost": (synthesis_payload.get("report_facts") or {}).get("task_delay_cost"),
            "recommendation_count": len(synthesis_payload.get("structured_recommendations", []) or []),
            "node_count": len(reasoning_graph.get("nodes", [])) if isinstance(reasoning_graph, dict) else 0,
            "edge_count": len(reasoning_graph.get("edges", [])) if isinstance(reasoning_graph, dict) else 0,
        },
    )


def _full_synthesis_payload(rca_session_id: str, result: dict[str, Any]) -> dict[str, Any]:
    """Prefer the server-side full synthesis over the compact Neko tool payload."""
    try:
        payload = state.rca_analyzer.synthesize(rca_session_id)
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass
    payload = result.get("synthesis") or _extract_synthesis_payload(result.get("events", []))
    return payload if isinstance(payload, dict) else {}


def _build_frontend_state(
    *,
    rca_session_id: str,
    task_id: int,
    steps: list[dict[str, object]],
    synthesis_payload: dict[str, Any],
    reasoning_graph: dict[str, object],
    status: str,
    goal_completion: dict[str, Any],
    rca_session_snapshot: dict[str, Any],
) -> dict[str, object]:
    report_facts = synthesis_payload.get("report_facts")
    if not isinstance(report_facts, dict):
        report_facts = {}
    evidence_ids = synthesis_payload.get("evidence_ids")
    if not isinstance(evidence_ids, list):
        evidence_ids = []

    graph_nodes = reasoning_graph.get("nodes", []) if isinstance(reasoning_graph, dict) else []
    graph_edges = reasoning_graph.get("edges", []) if isinstance(reasoning_graph, dict) else []
    return {
        "session_id": rca_session_id,
        "task_id": str(task_id),
        "status": status,
        "step_count": len(steps),
        "steps": [_frontend_step(step, idx + 1) for idx, step in enumerate(steps)],
        "known_facts": _known_facts_from_report(task_id, report_facts),
        "evidence_store": _evidence_store_from_synthesis(evidence_ids, synthesis_payload),
        "frontier_entities": reasoning_graph.get("frontier_entities", []) if isinstance(reasoning_graph, dict) else [],
        "open_questions": synthesis_payload.get("insufficient_evidence", []),
        "answer_sufficiency": {
            "answer_sufficient": status == "COMPLETED",
            "reason": str(goal_completion.get("reason") or "NekoClaw completed RCA synthesis."),
        },
        "answer_goal": goal_completion.get("answer_goal") or _nested_get(rca_session_snapshot, "context", "answer_goal"),
        "stop_guidance": goal_completion,
        "recommendations": synthesis_payload.get("recommendations", []),
        "structured_recommendations": synthesis_payload.get("structured_recommendations", []),
        "recommendation_evidence": synthesis_payload.get("recommendation_evidence", []),
        "debug_trace": synthesis_payload.get("debug_trace", []),
        "reasoning_graph": {
            "nodes": graph_nodes,
            "edges": graph_edges,
        },
    }


def _safe_goal_completion(rca_session_id: str) -> dict[str, Any]:
    try:
        completion = state.rca_analyzer.evaluate_goal_completion(rca_session_id)
        if isinstance(completion, dict):
            try:
                session = state.rca_analyzer.get_session(rca_session_id)
                answer_goal = _nested_get(session, "context", "answer_goal")
                if answer_goal is not None:
                    completion = {**completion, "answer_goal": answer_goal}
            except Exception:
                pass
            return completion
    except Exception as exc:
        return {"can_synthesize": False, "reason": str(exc)}
    return {}


def _safe_get_rca_session(rca_session_id: str) -> dict[str, Any]:
    try:
        session = state.rca_analyzer.get_session(rca_session_id)
    except Exception:
        return {}
    return session if isinstance(session, dict) else {}


def _nested_get(data: dict[str, Any], *keys: str) -> Any:
    current: Any = data
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _frontend_step(step: dict[str, object], index: int) -> dict[str, object]:
    action_name = str(step.get("action_name") or step.get("tool_name") or "unknown_action")
    observation = str(step.get("observation") or "")
    status = str(step.get("status") or "ok")
    arguments = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
    entity = step.get("entity_before")
    entity_id = entity.get("id") if isinstance(entity, dict) else None
    return {
        "step": int(step.get("step_id") or step.get("step") or index),
        "decision": {
            "answer_sufficient": action_name == "synthesize_current_evidence",
            "reason": observation,
            "next_action": {
                "name": action_name,
                "entity_id": entity_id,
                "arguments": arguments,
            },
        },
        "action_result": {
            "action_name": action_name,
            "status": status,
            "observation": observation,
            "facts": [],
            "evidence": [{"id": ev_id, "type": "rca", "supports": []} for ev_id in step.get("evidence_ids", [])]
            if isinstance(step.get("evidence_ids"), list)
            else [],
        },
        "raw_step": step,
    }


def _known_facts_from_report(task_id: int, report_facts: dict[str, Any]) -> list[dict[str, object]]:
    facts: list[dict[str, object]] = []

    def add(key: str, subject: str, value: Any, unit: str | None = None) -> None:
        if value in (None, "", []):
            return
        item: dict[str, object] = {
            "key": key,
            "subject": subject,
            "value": value,
        }
        if unit:
            item["unit"] = unit
        facts.append(item)

    task_subject = f"task:{task_id}"
    order_code = report_facts.get("order_code")
    order_subject = f"order:{order_code}" if order_code else "order:unknown"

    add("task.delay_cost", task_subject, report_facts.get("task_delay_cost"), "cost")
    add("task.total_cost", task_subject, report_facts.get("task_total_cost"), "cost")
    add("task.dominant_cost_type", task_subject, report_facts.get("primary_cost_driver"))
    add("task.related_order", task_subject, order_code)
    add("order.late_quantity", order_subject, report_facts.get("late_quantity"), "pieces")
    add("order.max_delay_days", order_subject, report_facts.get("delay_days"), "days")
    add("order.backlog_cost", order_subject, report_facts.get("backlog_cost"), "cost_per_piece_day")
    add("order.required_quantity", order_subject, report_facts.get("required_quantity"), "pieces")
    add("order.delivered_quantity", order_subject, report_facts.get("delivered_quantity"), "pieces")
    add("order.shortage_quantity", order_subject, report_facts.get("coverage_gap"), "pieces")
    return facts


def _evidence_store_from_synthesis(evidence_ids: list[Any], synthesis_payload: dict[str, Any]) -> list[dict[str, object]]:
    evidence = [
        {
            "id": str(ev_id),
            "type": "rca",
            "summary": str(ev_id),
            "supports": [],
        }
        for ev_id in evidence_ids
    ]
    for idx, cause in enumerate(synthesis_payload.get("possible_root_causes", []) or []):
        if not isinstance(cause, dict):
            continue
        evidence.append(
            {
                "id": f"root-cause:{idx + 1}",
                "type": "root_cause",
                "summary": str(cause.get("title") or cause.get("description") or "possible root cause"),
                "supports": cause.get("supporting_evidence", []),
            }
        )
    return evidence


def _run_backend_rca_fallback(*, rca_session_id: str, task_id: int, reason: str) -> dict[str, Any]:
    """Keep the web UI usable when the LLM returns plain text instead of RCA tool calls."""
    task_actions = [
        "inspect_cost_profile",
        "list_delay_cost_orders",
        "list_late_delivery_orders",
        "list_task_delivery_relations",
        "list_task_production_relations",
        "inspect_task_logs",
    ]
    order_actions = [
        "inspect_order_deliveries",
        "inspect_order_delay_cost",
        "inspect_order_demand",
        "calculate_order_coverage_gap",
        "rank_order_items",
    ]
    item_actions = [
        "inspect_item_inventory",
        "inspect_item_production",
        "inspect_item_bom_materials",
        "calculate_bom_material_requirements",
        "calculate_bom_material_shortage",
        "inspect_item_substitutions",
        "inspect_task_substitution_for_item",
        "inspect_item_logs",
    ]

    for action_name in task_actions:
        _run_fallback_action(rca_session_id, action_name)

    if _jump_to_recent_entity(rca_session_id, "Order"):
        for action_name in order_actions:
            _run_fallback_action(rca_session_id, action_name)

    if _jump_to_recent_entity(rca_session_id, "Item"):
        for action_name in item_actions:
            _run_fallback_action(rca_session_id, action_name)

    return _synthesize_existing_session_result(
        rca_session_id=rca_session_id,
        task_id=task_id,
        events=[],
        decision_maker="backend-rca-fallback",
        fallback_used=True,
        fallback_reason=reason,
    )


def _safe_get_reasoning_graph(rca_session_id: str) -> dict[str, object]:
    try:
        graph = state.rca_analyzer.get_reasoning_graph(rca_session_id)
    except Exception as exc:
        return {"nodes": [], "edges": [], "error": str(exc)}
    if not isinstance(graph, dict):
        return {"nodes": [], "edges": []}
    return graph


def _synthesize_existing_session_result(
    *,
    rca_session_id: str,
    task_id: int,
    events: list[dict[str, Any]],
    decision_maker: str,
    fallback_used: bool,
    fallback_reason: str,
) -> dict[str, Any]:
    synthesis = state.rca_analyzer.synthesize(rca_session_id)
    session = state.rca_analyzer.get_session(rca_session_id)
    return {
        "run_id": f"{decision_maker}-{rca_session_id}",
        "answer": str(synthesis.get("final_answer") or synthesis.get("answer") or ""),
        "events": events,
        "steps_override": session.get("steps", []),
        "tool_call_count": _count_tool_calls(events),
        "rca_tool_call_count": _count_rca_tool_calls(events),
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "decision_maker": decision_maker,
        "task_id": task_id,
        "synthesis": synthesis,
    }


def _session_goal_can_synthesize(rca_session_id: str) -> bool:
    try:
        completion = state.rca_analyzer.evaluate_goal_completion(rca_session_id)
    except Exception:
        completion = {}
    if completion.get("can_synthesize") is True:
        return True

    # Keep the previous deep delay-cost guard as a conservative fallback for
    # sessions created before answer_goal existed or when guidance evaluation
    # cannot classify the current question.
    return _session_direct_delay_chain_closed(rca_session_id) and _session_has_deep_rca_evidence(rca_session_id)


def _session_direct_delay_chain_closed(rca_session_id: str) -> bool:
    try:
        session = state.rca_analyzer.get_session(rca_session_id)
    except Exception:
        return False

    task_delay_cost = None
    late_quantity = None
    delay_days = None
    backlog_cost = None
    computed_delay_cost = None
    order_seen = False

    for step in session.get("steps", []):
        if not isinstance(step, dict):
            continue
        for entity_key in ("entity_before", "entity_after"):
            entity = step.get(entity_key)
            if not isinstance(entity, dict):
                continue
            summary = entity.get("summary") if isinstance(entity.get("summary"), dict) else {}
            entity_type = entity.get("type")
            if entity_type == "Task":
                task_delay_cost = _first_float(task_delay_cost, summary.get("delay_cost"))
            elif entity_type == "Order":
                order_seen = True
                late_quantity = _first_float(late_quantity, summary.get("late_quantity"), summary.get("delayed_quantity"))
                delay_days = _first_float(delay_days, summary.get("delay_days"), summary.get("max_delay_days"))
                backlog_cost = _first_float(backlog_cost, summary.get("backlog_cost"))
                computed_delay_cost = _first_float(computed_delay_cost, summary.get("computed_delay_cost"), summary.get("delay_cost"))

    if computed_delay_cost is None and all(v is not None for v in (late_quantity, delay_days, backlog_cost)):
        computed_delay_cost = late_quantity * delay_days * backlog_cost  # type: ignore[operator]

    return (
        (task_delay_cost or 0) > 0
        and order_seen
        and (late_quantity or 0) > 0
        and (delay_days or 0) > 0
        and (backlog_cost or 0) > 0
        and _float_close(computed_delay_cost, task_delay_cost)
    )


def _session_has_deep_rca_evidence(rca_session_id: str) -> bool:
    try:
        session = state.rca_analyzer.get_session(rca_session_id)
    except Exception:
        return False
    deep_actions = {
        "inspect_item_bom_materials",
        "calculate_bom_material_requirements",
        "calculate_bom_material_shortage",
        "inspect_item_substitutions",
        "inspect_task_substitution_for_item",
        "inspect_machine_production_sequence",
        "inspect_machine_load",
        "inspect_machine_item_switches",
        "inspect_machine_tool_switches",
        "inspect_tool_usage",
        "inspect_tool_availability",
    }
    machine_tool_actions = {
        "inspect_machine_production_sequence",
        "inspect_machine_load",
        "inspect_machine_item_switches",
        "inspect_machine_tool_switches",
        "inspect_tool_usage",
        "inspect_tool_availability",
    }
    has_machine_tool_clue = False
    has_machine_tool_verification = False
    has_any_deep_action = False
    for step in session.get("steps", []):
        if not isinstance(step, dict):
            continue
        observation = str(step.get("observation") or "")
        if "machine_" in observation or "tool_" in observation or "机器" in observation or "设备" in observation or "工装" in observation or "切换" in observation:
            has_machine_tool_clue = True
        if step.get("status") == "ok" and step.get("action_name") in machine_tool_actions:
            has_machine_tool_verification = True
        if step.get("status") == "ok" and step.get("action_name") in deep_actions:
            has_any_deep_action = True
    if has_machine_tool_clue and not has_machine_tool_verification:
        return False
    return has_any_deep_action


def _first_float(*values: Any) -> float | None:
    for value in values:
        if value is None or value == "":
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            return number
    return None


def _float_close(left: Any, right: Any) -> bool:
    a = _first_float(left)
    b = _first_float(right)
    if a is None or b is None:
        return False
    return abs(a - b) <= max(1e-6, abs(b) * 0.001)


def _run_fallback_action(rca_session_id: str, action_name: str) -> None:
    try:
        state.rca_analyzer.run_next_step(rca_session_id, action_name, {})
    except Exception:
        # The fallback is best-effort; individual action errors are recorded by the RCA framework when possible.
        return


def _jump_to_recent_entity(rca_session_id: str, entity_type: str) -> bool:
    generic_id = entity_type.lower()
    id_prefix = f"{generic_id}:"
    candidates: list[str] = []
    try:
        session = state.rca_analyzer.get_session(rca_session_id)
    except Exception:
        return False

    for step in reversed(session.get("steps", [])):
        if not isinstance(step, dict):
            continue
        for key in ("selected_next_entity_ids", "added_entity_ids"):
            values = step.get(key)
            if not isinstance(values, list):
                continue
            for value in values:
                if not isinstance(value, str):
                    continue
                if value == generic_id or value.startswith(id_prefix):
                    candidates.append(value)

    seen: set[str] = set()
    for entity_id in candidates:
        if entity_id in seen:
            continue
        seen.add(entity_id)
        try:
            response = state.rca_analyzer.jump_to_entity(rca_session_id, entity_id)
        except Exception:
            continue
        context = response.get("context") if isinstance(response, dict) else {}
        if isinstance(context, dict) and context.get("current_entity_type") == entity_type:
            return True
    return False


def _build_neko_rca_message(question: str, task_id: int, order_code: str | None, rca_session_id: str) -> str:
    order_part = f"\nOrder code: {order_code}" if order_code else ""
    run_nonce = uuid4().hex
    return (
        "/scheduling_rca\n"
        "SYSTEM OVERRIDE FOR THIS RUN.\n"
        f"Run nonce: {run_nonce}\n"
        "Use the scheduling-rca skill only. Do not use old order_delay_rca tools.\n"
        "Do not answer from memory, prior CLI sessions, or previous conclusions.\n"
        "A backend RCA session already exists. Do NOT call start_rca_session.\n"
        f"Existing RCA session_id: {rca_session_id}\n"
        "Your next assistant action MUST be an RCA tool/function call, not plain text.\n"
        "First tool call MUST be get_current_context with exactly this argument:\n"
        f'{{"session_id":"{rca_session_id}"}}\n'
        "After get_current_context returns, read answer_goal, cause_tree_summary, action_guidance, blocked_repeat_actions, and stop_guidance.\n"
        "Choose only from context.available_actions and call execute_entity_action when more evidence is needed.\n"
        "Prefer action_guidance.preferred_actions_on_current_entity when it is non-empty; do not call blocked_repeat_actions.\n"
        "Use action_guidance and cause_tree_summary as flexible priority advice, not as a fixed sequence.\n"
        "Use jump_to_entity when a more relevant Order, Item, or Machine is discovered.\n"
        "Use backtrack_focus when the current entity has no action that can advance the active cause branch.\n"
        "Call synthesize_current_evidence when stop_guidance.can_synthesize is true, or when remaining missing evidence is unavailable after reasonable attempts.\n"
        "Match analysis depth to answer_goal.required_depth: enumeration is shallow, causal_explanation is deeper, aggregation uses representative high-impact evidence.\n"
        f"Task ID: {task_id}{order_part}\n"
        f"User question: {question}\n"
        "Final answer must be a four-section RCA report in Chinese and must cite only facts returned by tools."
    )


async def _run_neko_until_synthesized(
    *,
    url: str,
    token: str | None,
    message: str,
    session_key: str,
    timeout_seconds: int,
    task_id: int,
    initial_rca_session_id: str | None = None,
) -> dict[str, Any]:
    max_rounds = int(os.environ.get("NEKOCLAW_RCA_MAX_CHAT_ROUNDS", "6"))
    merged_events: list[dict[str, Any]] = []
    last_result: dict[str, Any] = {}
    current_message = message
    rca_session_id: str | None = initial_rca_session_id

    for round_index in range(max_rounds):
        result = await run_neko_chat(
            url=url,
            token=token,
            message=current_message,
            session_key=f"{session_key}-round-{round_index + 1}",
            timeout_seconds=timeout_seconds,
        )
        last_result = result
        merged_events.extend(result.get("events", []))
        rca_session_id = _extract_rca_session_id(merged_events) or rca_session_id

        synthesis_payload = _extract_synthesis_payload(merged_events)
        if synthesis_payload:
            result["events"] = merged_events
            result["tool_call_count"] = _count_tool_calls(merged_events)
            result["rca_tool_call_count"] = _count_rca_tool_calls(merged_events)
            result["synthesis"] = synthesis_payload
            return result

        if _has_tool_call(merged_events, "synthesize_current_evidence"):
            result["events"] = merged_events
            result["tool_call_count"] = _count_tool_calls(merged_events)
            result["rca_tool_call_count"] = _count_rca_tool_calls(merged_events)
            return result

        if rca_session_id and _session_goal_can_synthesize(rca_session_id):
            return _synthesize_existing_session_result(
                rca_session_id=rca_session_id,
                task_id=task_id,
                events=merged_events,
                decision_maker="nekoclaw-agent+goal-aware-backend-stop",
                fallback_used=False,
                fallback_reason="answer_goal stop guidance is satisfied",
            )

        if _count_tool_call_by_name(merged_events, "execute_entity_action") >= 6:
            current_message = _build_neko_force_synthesize_message(task_id, rca_session_id)
        else:
            current_message = _build_neko_continue_message(task_id, round_index + 1, rca_session_id)

    if last_result:
        last_result["events"] = merged_events
        last_result["tool_call_count"] = _count_tool_calls(merged_events)
        last_result["rca_tool_call_count"] = _count_rca_tool_calls(merged_events)
        if _count_tool_call_by_name(merged_events, "execute_entity_action") > 0:
            return last_result

    raise NekoGatewayError("NekoClaw stopped before executing RCA actions.")


def _build_neko_continue_message(task_id: int, round_number: int, rca_session_id: str | None) -> str:
    session_part = (
        f"Existing RCA session_id: {rca_session_id}. Do not call start_rca_session.\n"
        "Your next action MUST call get_current_context with this session_id.\n"
        if rca_session_id
        else "If there is no RCA session, call start_rca_session first.\n"
    )
    return (
        "/scheduling_rca\n"
        f"Continue RCA for task_id={task_id}. Continue request round={round_number}.\n"
        "Do not output a natural-language plan. The next assistant action MUST be an RCA tool/function call.\n"
        f"{session_part}"
        "Then read answer_goal/cause_tree_summary/action_guidance/blocked_repeat_actions/stop_guidance and choose one action from available_actions if more evidence is needed.\n"
        "If a relevant Order/Item/Machine is available, call jump_to_entity.\n"
        "Do not retry blocked_repeat_actions. When stop_guidance.can_synthesize is true, call synthesize_current_evidence."
    )


def _build_neko_force_synthesize_message(task_id: int, rca_session_id: str | None) -> str:
    session_part = f"session_id={rca_session_id}." if rca_session_id else "Use the existing RCA session."
    return (
        "/scheduling_rca\n"
        f"For task_id={task_id}, call synthesize_current_evidence using collected evidence. {session_part}\n"
        "Do not output a plan. The next assistant action MUST be the synthesize_current_evidence tool call."
    )


def _has_tool_call(events: list[dict[str, Any]], tool_name: str) -> bool:
    return _count_tool_call_by_name(events, tool_name) > 0


def _count_tool_call_by_name(events: list[dict[str, Any]], tool_name: str) -> int:
    return sum(
        1
        for event in events
        if event.get("type") == "tool_execution_start" and event.get("tool_name") == tool_name
    )


def _count_tool_calls(events: list[dict[str, Any]]) -> int:
    return sum(1 for event in events if event.get("type") == "tool_execution_start")


def _count_rca_tool_calls(events: list[dict[str, Any]]) -> int:
    rca_tools = {
        "start_rca_session",
        "get_current_context",
        "execute_entity_action",
        "jump_to_entity",
        "backtrack_focus",
        "get_reasoning_graph",
        "synthesize_current_evidence",
    }
    return sum(
        1
        for event in events
        if event.get("type") == "tool_execution_start" and event.get("tool_name") in rca_tools
    )


def _extract_rca_session_id(events: list[dict[str, Any]]) -> str | None:
    for event in reversed(events):
        if event.get("type") != "tool_execution_end":
            continue
        raw_result = event.get("result")
        if not isinstance(raw_result, str) or "session_id" not in raw_result:
            continue
        try:
            data = json.loads(raw_result)
        except json.JSONDecodeError:
            continue
        session_id = data.get("session_id")
        if isinstance(session_id, str) and session_id:
            return session_id
    return None


def _extract_synthesis_payload(events: list[dict[str, Any]]) -> dict[str, Any]:
    for event in reversed(events):
        if event.get("type") != "tool_execution_end":
            continue
        raw_result = event.get("result")
        if not isinstance(raw_result, str):
            continue
        try:
            data = json.loads(raw_result)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        if event.get("tool_name") == "synthesize_current_evidence":
            return data
        if data.get("forced_synthesis") is True and data.get("final_answer"):
            return data
    return {}


def _build_neko_retry_message(
    question: str,
    task_id: int,
    order_code: str | None,
    previous_error: str,
    rca_session_id: str | None,
) -> str:
    order_part = f"\norder_code: {order_code}" if order_code else ""
    session_part = f"session_id={rca_session_id}" if rca_session_id else f"task_id={task_id}"
    return (
        "/scheduling_rca\n"
        "The previous response is invalid because it did not execute any RCA tool.\n"
        f"Previous error: {previous_error}\n\n"
        "Do not output explanation, planning text, or a remembered conclusion.\n"
        "Your next assistant action MUST be this function/tool call:\n"
        "tool name: get_current_context\n"
        "arguments:\n"
        "{\n"
        f'  "session_id": "{rca_session_id or ""}"\n'
        "}\n\n"
        f"Known context: {session_part}\n"
        "After get_current_context returns, read cause_tree_summary/action_guidance/blocked_repeat_actions, choose from available_actions, and call execute_entity_action."
        f"\nTask ID: {task_id}{order_part}\n"
        f"User question: {question}"
    )


def _neko_events_to_steps(events: list[dict[str, Any]]) -> list[dict[str, object]]:
    steps: list[dict[str, object]] = []
    pending: dict[str, dict[str, Any]] = {}
    for event in events:
        event_type = str(event.get("type") or "")
        if event_type == "tool_execution_start":
            call_id = str(event.get("tool_call_id") or len(pending))
            pending[call_id] = event
            continue
        if event_type != "tool_execution_end":
            continue
        call_id = str(event.get("tool_call_id") or "")
        start = pending.pop(call_id, {})
        name = str(event.get("tool_name") or start.get("tool_name") or "tool")
        raw_result = str(event.get("result") or "")
        steps.append({
            "step_id": len(steps) + 1,
            "action_name": name,
            "status": "error" if event.get("is_error") else "ok",
            "observation": _summarize_tool_result(raw_result),
            "arguments": start.get("args") or {},
            "raw_event": {"start": start, "end": event},
        })
    return steps


def _summarize_tool_result(raw_result: str) -> str:
    if not raw_result:
        return "工具执行完成。"
    try:
        data = json.loads(raw_result)
    except json.JSONDecodeError:
        return raw_result[:1000]
    if isinstance(data, dict):
        for key in ("observation", "answer", "final_answer"):
            value = data.get(key)
            if isinstance(value, str) and value:
                return value[:1000]
        context = data.get("context")
        if isinstance(context, dict) and context.get("observation"):
            return str(context["observation"])[:1000]
        if data.get("error"):
            return json.dumps(data, ensure_ascii=False)[:1000]
    return json.dumps(data, ensure_ascii=False)[:1000]


def _fallback_answer_from_tool_steps(steps: list[dict[str, object]]) -> str:
    lines = [
        "## 问题理解",
        "",
        "NekoClaw 已执行 RCA 工具调用，但模型没有输出最终自然语言结论。",
        "",
        "## 推理过程",
        "",
    ]
    for idx, step in enumerate(steps, 1):
        lines.append(f"{idx}. **{step.get('action_name')}**：{step.get('observation')}")
    lines.extend([
        "",
        "## 可能根因",
        "",
        "当前需要查看上方工具链路中的 evidence/synthesize 结果来确认。",
        "",
        "## 处理建议",
        "",
        "1. 如果链路未包含 synthesize_current_evidence，说明 Agent 尚未完成最终归纳，应继续优化提示或增加最大轮次。",
    ])
    return "\n".join(lines)
