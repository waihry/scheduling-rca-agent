"""新 RCA 框架分析器 — 将 Gateway + State + Actions 桥接到 API 层。

替代旧 OrderDelayAgentAnalyzer 的固定流程，使用 ontology-guided ReAct 模式。

Docker 兼容：
  - Docker 内：case/ 被 volume-mount 到 /app/case/，/app 已在 PYTHONPATH
  - 本地开发：pyproject.toml 或手动设置 PYTHONPATH 指向项目根目录
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

# 确保 case/ 父目录在 sys.path 上，使 case.scheduling_rca 可导入
# Docker 内：PYTHONPATH=/app 已由 docker-compose 设置，sys.path 自动包含
# 本地开发：需找到 db_analysis/ 目录
_rca_path = os.environ.get("RCA_MODULE_PATH")
if not _rca_path:
    # 回退：自动检测（本地开发时 app/rca_analyzer.py 上级第4层 = db_analysis/）
    _rca_path = str(Path(__file__).resolve().parents[4])
if _rca_path not in sys.path:
    sys.path.insert(0, _rca_path)

from case.scheduling_rca.graph.graph_queries import GraphQueryExecutor
from case.scheduling_rca.sql.sql_registry import SqlRegistry
from case.scheduling_rca.sql.sql_executor import SqlExecutor
from case.scheduling_rca.actions.action_registry import import_and_register_all
from case.scheduling_rca.gateway.action_gateway import ActionGateway
from case.scheduling_rca.gateway.entity_resolver import resolve_initial_entity, classify_question_intent
from case.scheduling_rca.gateway.context_builder import build_current_context, build_action_observation
from case.scheduling_rca.gateway.answer_goal import build_goal_guidance, evaluate_goal_completion, infer_answer_goal
from case.scheduling_rca.gateway.cause_tree import filter_available_actions
from case.scheduling_rca.gateway.backtrack_manager import backtrack
from case.scheduling_rca.ontology.ontology_service import get_actions_for_entity
from case.scheduling_rca.state.rca_state import RCAState
from case.scheduling_rca.state import state_store as st
from case.scheduling_rca.state import frontier as frontier_mgr
from case.scheduling_rca.tools.synthesis_tools import handle_synthesize_current_evidence
from case.scheduling_rca.recommendation_agent import RecommendationAgent

# 启动时注册所有 action handler
import_and_register_all()


def _fmt_graph(value: Any) -> str:
    if value is None or value == "":
        return "-"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return f"{number:.2f}".rstrip("0").rstrip(".")


class SchedulingRcaAnalyzer:
    """新 RCA 分析器：ReAct + Ontology-guided。"""

    MAX_STEPS = 30

    def __init__(
        self,
        graph_store: Any,
        sqlite_repo: Any,
        sql_bindings_path: Path,
    ) -> None:
        self.graph_executor = GraphQueryExecutor(graph_store)
        self.sql_registry = SqlRegistry(sql_bindings_path)
        self.sql_executor = SqlExecutor(self.sql_registry, sqlite_repo)
        self.gateway = ActionGateway()
        self.sessions: dict[str, dict[str, Any]] = {}

    # ── Session management (compat with old API) ──

    def start_session(self, question: str, task_id: int, order_code: str | None = None) -> dict[str, Any]:
        from uuid import uuid4

        params = {"task_id": task_id}
        if order_code:
            params["order_code"] = order_code

        initial_entity = resolve_initial_entity(question, params)
        intent = classify_question_intent(question)
        answer_goal = infer_answer_goal(question, initial_entity_type=initial_entity.type)
        session_id = f"rca_{uuid4().hex[:12]}"
        graph_id = f"scheduling-rca:{task_id}:all"

        state = RCAState(
            session_id=session_id,
            task_id=task_id,
            question=question,
            question_intent=intent,
            answer_goal=answer_goal,
            graph_id=graph_id,
            current_entity=initial_entity,
        )
        st.save_session(state)

        all_available_actions = get_actions_for_entity(initial_entity.type)
        filter_info = filter_available_actions(state, all_available_actions)
        available_actions = filter_info["available_actions"]
        goal_guidance = build_goal_guidance(state, available_actions)

        return {
            "session_id": session_id,
            "graph_id": graph_id,
            "state": "INITIAL",
            "is_terminal": False,
            "next_actions": [a.name for a in available_actions],
            "context": {
                "current_entity_type": initial_entity.type,
                "current_entity_id": initial_entity.id,
                "question_intent": intent,
                "answer_goal": answer_goal,
                "action_guidance": goal_guidance["action_guidance"],
                "stop_guidance": goal_guidance["stop_guidance"],
                "cause_tree_summary": goal_guidance["cause_tree_summary"],
            },
            "steps": [],
            "answer": "",
            "available_actions": [
                {"name": a.name, "description": a.description}
                for a in available_actions
            ],
            "answer_goal": goal_guidance["answer_goal"],
            "action_guidance": goal_guidance["action_guidance"],
            "stop_guidance": goal_guidance["stop_guidance"],
            "cause_tree_summary": goal_guidance["cause_tree_summary"],
            "executed_actions_on_current_entity": filter_info["executed_actions_on_current_entity"],
            "blocked_repeat_actions": filter_info["blocked_repeat_actions"],
        }

    def get_session(self, session_id: str) -> dict[str, Any]:
        state = st.load_session(session_id)
        all_available = get_actions_for_entity(state.current_entity.type) if state.current_entity else []
        filter_info = filter_available_actions(state, all_available)
        available = filter_info["available_actions"]
        goal_guidance = build_goal_guidance(state, available)
        if self._should_hard_stop(state, goal_guidance["stop_guidance"]):
            return self._goal_satisfied_response(state, goal_guidance["stop_guidance"])
        return {
            "session_id": state.session_id,
            "graph_id": state.graph_id,
            "state": "ACTIVE",
            "is_terminal": False,
            "next_actions": [a.name for a in available],
            "context": {
                "current_entity_type": state.current_entity.type if state.current_entity else None,
                "current_entity_id": state.current_entity.id if state.current_entity else None,
                "step_count": state.step_count,
                "question_intent": state.question_intent,
                "answer_goal": goal_guidance["answer_goal"],
                "action_guidance": goal_guidance["action_guidance"],
                "stop_guidance": goal_guidance["stop_guidance"],
                "cause_tree_summary": goal_guidance["cause_tree_summary"],
            },
            "steps": [s.model_dump() for s in state.reasoning_trace],
            "answer": "",
            "available_actions": [
                {"name": a.name, "description": a.description}
                for a in available
            ],
            "answer_goal": goal_guidance["answer_goal"],
            "action_guidance": goal_guidance["action_guidance"],
            "stop_guidance": goal_guidance["stop_guidance"],
            "cause_tree_summary": goal_guidance["cause_tree_summary"],
            "executed_actions_on_current_entity": filter_info["executed_actions_on_current_entity"],
            "blocked_repeat_actions": filter_info["blocked_repeat_actions"],
        }

    def run_next_step(
        self,
        session_id: str,
        requested_action: str | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        state = st.load_session(session_id)

        all_available = get_actions_for_entity(state.current_entity.type) if state.current_entity else []
        filter_info = filter_available_actions(state, all_available)
        available = filter_info["available_actions"]
        available_names = [a.name for a in available]
        completion = evaluate_goal_completion(state, available_names=available_names)
        if self._should_hard_stop(state, completion):
            return self._goal_satisfied_response(state, completion)

        action_name = requested_action or (available_names[0] if available_names else None)
        if not action_name:
            return self._session_response(state, [])

        # 执行 action
        context, result = self.gateway.execute(
            session_id,
            action_name,
            arguments or {},
            graph_executor=self.graph_executor,
            sql_executor=self.sql_executor,
        )

        # 重载 state
        state = st.load_session(session_id)
        all_new_available = get_actions_for_entity(state.current_entity.type) if state.current_entity else []
        filter_info = filter_available_actions(state, all_new_available)
        new_available = filter_info["available_actions"]
        goal_guidance = build_goal_guidance(state, new_available)
        if self._should_hard_stop(state, goal_guidance["stop_guidance"]):
            return self._goal_satisfied_response(
                state,
                goal_guidance["stop_guidance"],
                observation=result.observation,
                anomaly_signals=result.anomaly_labels,
                discovered_entities=[
                    {"id": e.id, "type": e.type, "summary": e.summary}
                    for e in result.new_entities[:10]
                ],
            )

        return {
            "session_id": session_id,
            "graph_id": state.graph_id,
            "state": result.status.upper(),
            "is_terminal": False,
            "next_actions": [a.name for a in new_available],
            "context": {
                "current_entity_type": state.current_entity.type if state.current_entity else None,
                "current_entity_id": state.current_entity.id if state.current_entity else None,
                "step_count": state.step_count,
                "observation": result.observation,
                "answer_goal": goal_guidance["answer_goal"],
                "action_guidance": goal_guidance["action_guidance"],
                "stop_guidance": goal_guidance["stop_guidance"],
                "cause_tree_summary": goal_guidance["cause_tree_summary"],
                "recommended_focus": [
                    {"id": e.id, "type": e.type, "summary": e.summary}
                    for e in result.recommended_focus[:5]
                ],
                "suggested_next_actions": result.recommended_followups[:5],
                "decision_hints": result.decision_hints[:8],
                "working_hypotheses": result.possible_hypotheses,
            },
            "steps": [s.model_dump() for s in state.reasoning_trace],
            "answer": "",
            "available_actions": [
                {"name": a.name, "description": a.description}
                for a in new_available
            ],
            "observation": result.observation,
            "anomaly_signals": result.anomaly_labels,
            "discovered_entities": [
                {"id": e.id, "type": e.type, "summary": e.summary}
                for e in result.new_entities[:10]
            ],
            "recommended_focus": [
                {"id": e.id, "type": e.type, "summary": e.summary}
                for e in result.recommended_focus[:5]
            ],
            "suggested_next_actions": result.recommended_followups[:5],
            "decision_hints": result.decision_hints[:8],
            "working_hypotheses": result.possible_hypotheses,
            "answer_goal": goal_guidance["answer_goal"],
            "action_guidance": goal_guidance["action_guidance"],
            "stop_guidance": goal_guidance["stop_guidance"],
            "cause_tree_summary": goal_guidance["cause_tree_summary"],
            "executed_actions_on_current_entity": filter_info["executed_actions_on_current_entity"],
            "blocked_repeat_actions": filter_info["blocked_repeat_actions"],
        }

    def jump_to_entity(self, session_id: str, entity_id: str) -> dict[str, Any]:
        state = st.load_session(session_id)

        target = state.visited_entities.get(entity_id)
        if target is None:
            for e in state.frontier_entities:
                if e.id == entity_id:
                    target = e
                    break

        if target is None:
            raise ValueError(f"Entity {entity_id} not found in visited or frontier entities.")

        state.focus_stack.append(state.current_entity)
        state.current_entity = target
        st.save_session(state)

        available = get_actions_for_entity(target.type)
        return self._session_response(state, available)

    def backtrack(self, session_id: str, mode: str = "parent") -> dict[str, Any]:
        state = st.load_session(session_id)
        result = backtrack(state, mode)
        st.save_session(state)

        available = get_actions_for_entity(state.current_entity.type) if state.current_entity else []
        return {
            **self._session_response(state, available),
            "backtrack_result": result,
        }

    def get_reasoning_graph(self, session_id: str) -> dict[str, Any]:
        state = st.load_session(session_id)
        nodes = []
        for entity in state.visited_entities.values():
            nodes.append({
                "id": entity.id, "type": entity.type, "label": entity.label,
                "key": entity.key, "summary": entity.summary, "visual": entity.visual,
            })
        if state.current_entity:
            nodes.append({
                "id": state.current_entity.id, "type": state.current_entity.type,
                "label": state.current_entity.label,
                "key": state.current_entity.key,
                "summary": state.current_entity.summary,
                "visual": state.current_entity.visual,
            })

        edges = []
        for edge in state.visited_edges.values():
            edges.append({
                "id": edge.id, "source": edge.source, "target": edge.target,
                "relation": edge.relation, "properties": edge.properties,
                "source_table": edge.source_table, "source_row_id": edge.source_row_id,
                "visual": edge.visual,
            })

        self._append_proof_graph(state, nodes, edges)

        return {
            "session_id": session_id,
            "current_entity_id": state.current_entity.id if state.current_entity else None,
            "nodes": nodes,
            "edges": edges,
            "steps": [s.model_dump() for s in state.reasoning_trace],
            "frontier_entities": [
                {"id": e.id, "type": e.type, "summary": e.summary}
                for e in state.frontier_entities[:5]
            ],
        }

    def _append_proof_graph(self, state: RCAState, nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> None:
        """Add business evidence nodes so the frontend graph shows the RCA proof chain."""

        def node_exists(node_id: str) -> bool:
            return any(node.get("id") == node_id for node in nodes)

        def edge_exists(edge_id: str) -> bool:
            return any(edge.get("id") == edge_id for edge in edges)

        def add_node(node_id: str, node_type: str, label: str, summary: dict[str, Any]) -> None:
            if node_exists(node_id):
                return
            nodes.append({
                "id": node_id,
                "type": node_type,
                "label": label,
                "key": {"evidence_id": node_id} if node_type == "Evidence" else {},
                "summary": summary,
                "visual": {"status": "evidence", "severity": summary.get("severity", "normal")},
            })

        def add_edge(source: str | None, relation: str, target: str | None, properties: dict[str, Any]) -> None:
            if not source or not target:
                return
            edge_id = f"proof:{source}|{relation}|{target}"
            if edge_exists(edge_id):
                return
            edges.append({
                "id": edge_id,
                "source": source,
                "target": target,
                "relation": relation,
                "properties": properties,
                "source_table": properties.get("source_table"),
                "source_row_id": properties.get("source_row_id"),
                "visual": {"status": "evidence", "severity": properties.get("severity", "normal")},
            })

        def find_entity(entity_type: str, *codes: Any) -> str | None:
            text_codes = [str(code) for code in codes if code not in (None, "")]
            for node in nodes:
                if node.get("type") != entity_type:
                    continue
                haystack = " ".join([
                    str(node.get("id") or ""),
                    str(node.get("label") or ""),
                    json.dumps(node.get("key") or {}, ensure_ascii=False),
                    json.dumps(node.get("summary") or {}, ensure_ascii=False),
                ])
                if not text_codes or any(code in haystack for code in text_codes):
                    return str(node.get("id"))
            return None

        def ensure_item(code: Any, summary: dict[str, Any] | None = None) -> str | None:
            if not code:
                return None
            found = find_entity("Item", code)
            if found:
                return found
            node_id = f"item:{code}"
            add_node(node_id, "Item", f"Item {code}", {"item_code": str(code), **(summary or {})})
            return node_id

        facts = self._safe_report_facts(state.session_id)
        task_id = state.task_id
        task_node = find_entity("Task", task_id) or (f"task:{task_id}" if task_id else None)
        order_node = find_entity("Order", facts.get("order_code"))
        finished_item = self._first_item_code(facts.get("key_items"))
        finished_item_node = find_entity("Item", finished_item)

        delay_cost = facts.get("task_delay_cost")
        total_cost = facts.get("task_total_cost")
        if delay_cost is not None:
            cost_id = f"evidence:cost:{task_id}"
            add_node(cost_id, "Evidence", f"延期成本 {_fmt_graph(delay_cost)}", {
                "stage": "cost",
                "delay_cost": delay_cost,
                "total_cost": total_cost,
                "driver": facts.get("primary_cost_driver"),
                "severity": "critical",
            })
            add_edge(task_node, "HAS_COST_EVIDENCE", cost_id, {"delay_cost": delay_cost, "total_cost": total_cost})

        late_quantity = facts.get("late_quantity")
        delay_days = facts.get("delay_days")
        delivered_quantity = facts.get("delivered_quantity")
        required_quantity = facts.get("required_quantity")
        coverage_gap = facts.get("coverage_gap")
        if order_node and (late_quantity is not None or delivered_quantity is not None):
            delivery_id = f"evidence:delivery:{task_id}"
            add_node(delivery_id, "Evidence", f"晚交 {_fmt_graph(late_quantity)} 件", {
                "stage": "delivery",
                "required_quantity": required_quantity,
                "delivered_quantity": delivered_quantity,
                "late_quantity": late_quantity,
                "delay_days": delay_days,
                "coverage_gap": coverage_gap,
                "severity": "critical" if (late_quantity or 0) > 0 else "normal",
            })
            add_edge(order_node, "HAS_DELIVERY_EVIDENCE", delivery_id, {
                "required_quantity": required_quantity,
                "delivered_quantity": delivered_quantity,
                "late_quantity": late_quantity,
                "delay_days": delay_days,
                "coverage_gap": coverage_gap,
            })

        backlog_cost = facts.get("backlog_cost")
        computed_delay_cost = facts.get("computed_delay_cost")
        if late_quantity is not None and delay_days is not None and backlog_cost is not None:
            calc_id = f"evidence:delay-calc:{task_id}"
            add_node(calc_id, "Evidence", f"{_fmt_graph(late_quantity)}×{_fmt_graph(delay_days)}×{_fmt_graph(backlog_cost)}", {
                "stage": "delay_cost_calculation",
                "late_quantity": late_quantity,
                "delay_days": delay_days,
                "backlog_cost": backlog_cost,
                "computed_delay_cost": computed_delay_cost,
                "task_delay_cost": delay_cost,
                "severity": "critical",
            })
            add_edge(order_node, "EXPLAINS_DELAY_COST", calc_id, {
                "formula": "late_quantity * delay_days * backlog_cost",
                "computed_delay_cost": computed_delay_cost,
                "task_delay_cost": delay_cost,
            })

        for shortage in facts.get("material_shortages") or []:
            if not isinstance(shortage, dict):
                continue
            material_code = shortage.get("material_item_code") or shortage.get("item_code")
            substitute_code = shortage.get("substitute_item_code")
            material_node = ensure_item(material_code, {
                "inventory_quantity": shortage.get("inventory_quantity"),
                "required_quantity": shortage.get("required_quantity") or shortage.get("material_required_quantity"),
            })
            substitute_node = ensure_item(substitute_code, {
                "inventory_quantity": shortage.get("substitute_available_quantity"),
            })
            shortage_id = f"evidence:bom-shortage:{task_id}:{material_code or 'material'}"
            add_node(shortage_id, "Evidence", f"原料缺口 {_fmt_graph(shortage.get('shortage_quantity'))}", {
                "stage": "bom_shortage",
                "material_item_code": material_code,
                "finished_item_code": shortage.get("finished_item_code") or finished_item,
                "usage_quantity": shortage.get("usage_quantity"),
                "required_quantity": shortage.get("required_quantity") or shortage.get("material_required_quantity"),
                "inventory_quantity": shortage.get("inventory_quantity"),
                "substitute_item_code": substitute_code,
                "substitute_available_quantity": shortage.get("substitute_available_quantity"),
                "shortage_quantity": shortage.get("shortage_quantity"),
                "severity": "critical",
            })
            add_edge(finished_item_node, "REQUIRES_MATERIAL", material_node, {
                "usage_quantity": shortage.get("usage_quantity"),
                "required_quantity": shortage.get("required_quantity") or shortage.get("material_required_quantity"),
            })
            add_edge(material_node, "SHORTAGE_EVIDENCE", shortage_id, dict(shortage))
            add_edge(material_node, "CAN_BE_SUBSTITUTED_BY", substitute_node, {
                "substitute_available_quantity": shortage.get("substitute_available_quantity"),
                "shortage_after_substitution": shortage.get("shortage_quantity"),
            })
            add_edge(substitute_node, "STILL_INSUFFICIENT_FOR", shortage_id, dict(shortage))

        for batch in facts.get("machine_production_batches") or []:
            if not isinstance(batch, dict):
                continue
            machine_node = find_entity("Machine", batch.get("machine_code"))
            item_node = find_entity("Item", batch.get("item_code"))
            batch_id = f"evidence:production-batch:{task_id}:{batch.get('machine_code')}:{batch.get('produced_quantity')}:{batch.get('production_day')}"
            add_node(batch_id, "Evidence", f"产出 {_fmt_graph(batch.get('produced_quantity'))}", {
                "stage": "production_batch",
                **batch,
                "severity": "normal",
            })
            add_edge(machine_node, "PRODUCED_BATCH", batch_id, batch)
            add_edge(batch_id, "PRODUCED_ITEM", item_node, batch)

    def _safe_report_facts(self, session_id: str) -> dict[str, Any]:
        try:
            payload = json.loads(handle_synthesize_current_evidence({"session_id": session_id}))
        except Exception:
            return {}
        facts = payload.get("report_facts")
        return facts if isinstance(facts, dict) else {}

    @staticmethod
    def _first_item_code(items: Any) -> str | None:
        if not isinstance(items, list):
            return None
        for item in items:
            if isinstance(item, dict) and item.get("item_code"):
                return str(item["item_code"])
        return None

    def auto_analyze(self, question: str, task_id: int, order_code: str | None = None) -> dict[str, Any]:
        """自动运行完整 RCA 分析（兼容前端一键分析）。"""
        # 1. 创建 session
        session_info = self.start_session(question, task_id, order_code)
        session_id = session_info["session_id"]
        graph_id = session_info["graph_id"]

        # 2. 自动运行多步
        for _ in range(self.MAX_STEPS):
            state = st.load_session(session_id)
            all_available = get_actions_for_entity(state.current_entity.type) if state.current_entity else []
            available = filter_available_actions(state, all_available)["available_actions"]
            completion = evaluate_goal_completion(state, available_names=[a.name for a in available])
            if self._should_hard_stop(state, completion):
                break
            available_names = [a.name for a in available]
            next_action = self._auto_decide_action(state, available_names)
            if next_action is None:
                next_entity = self._auto_pick_frontier_entity(state)
                if next_entity is not None:
                    self.jump_to_entity(session_id, next_entity.id)
                    continue
                break
            self.run_next_step(session_id, next_action)

        # 3. 合成结果
        synthesis = self.synthesize(session_id)
        state = st.load_session(session_id)

        # 4. 构建节点和边
        nodes_list = []
        for entity in state.visited_entities.values():
            nodes_list.append({"id": entity.id, "type": entity.type, "label": entity.label, "properties": {"summary": entity.summary}})
        if state.current_entity and state.current_entity.id not in state.visited_entities:
            nodes_list.append({"id": state.current_entity.id, "type": state.current_entity.type, "label": state.current_entity.label, "properties": {"summary": state.current_entity.summary}})

        edges_list = []
        for edge in state.visited_edges.values():
            edges_list.append({"source": edge.source, "relation": edge.relation, "target": edge.target, "properties": edge.properties, "id": edge.id})

        cost_entity = state.visited_entities.get(f"task:{task_id}", state.current_entity)
        delay_cost = cost_entity.summary.get("delay_cost", 0) if cost_entity else 0

        return {
            "session_id": session_id, "graph_id": graph_id, "state": "COMPLETED",
            "answer": synthesis.get("final_answer", ""),
            "steps": [s.model_dump() for s in state.reasoning_trace],
            "evidence_paths": [], "nodes": nodes_list, "edges": edges_list,
            "context": {"graph_id": graph_id, "task_id": task_id, "step_count": state.step_count},
            "summary": {"task_id": task_id, "graph_ready": True, "delay_cost": delay_cost,
                         "agent_step_count": state.step_count, "node_count": len(nodes_list), "edge_count": len(edges_list)},
        }

    def _auto_decide_action(self, state: RCAState, available_names: list[str]) -> str | None:
        done = {h.get("action_name") for h in state.action_history}
        priority = [
            "inspect_cost_profile", "list_delay_cost_orders", "list_late_delivery_orders",
            "list_uncovered_orders", "list_related_orders", "list_task_delivery_relations",
            "list_task_production_relations", "calculate_order_coverage_gap",
            "inspect_order_deliveries", "inspect_order_demand", "rank_order_items",
            "inspect_item_inventory", "inspect_item_bom_materials",
            "inspect_item_production", "inspect_item_resources",
            "inspect_machine_production_sequence", "inspect_machine_load",
            "diagnose_cost_mapping",
        ]
        # 如有异常信号，优先追查
        for h in state.hypotheses:
            t = h.get("anomaly_type", "")
            if t == "DelayCostPresent" and "list_delay_cost_orders" not in done:
                return "list_delay_cost_orders"
            if t == "OrderNotCovered" and "calculate_order_coverage_gap" not in done:
                return "calculate_order_coverage_gap"
        for a in priority:
            if a in available_names and a not in done:
                return a
        return None

    def synthesize(self, session_id: str) -> dict[str, Any]:
        import json
        result_json = handle_synthesize_current_evidence({"session_id": session_id})
        payload = json.loads(result_json)
        if not isinstance(payload, dict) or payload.get("error"):
            return payload
        try:
            current_state = st.load_session(session_id)
            payload = RecommendationAgent(self.sql_executor).enhance_synthesis(current_state, payload)
        except Exception as exc:
            payload.setdefault("recommendation_warnings", []).append(str(exc))
        return payload

    def evaluate_goal_completion(self, session_id: str) -> dict[str, Any]:
        state = st.load_session(session_id)
        all_available = get_actions_for_entity(state.current_entity.type) if state.current_entity else []
        available = filter_available_actions(state, all_available)["available_actions"]
        return evaluate_goal_completion(state, available_names=[a.name for a in available])

    @staticmethod
    def _should_hard_stop(state: RCAState, completion: dict[str, Any]) -> bool:
        goal = getattr(state, "answer_goal", {}) or {}
        return (
            goal.get("goal_type") == "enumeration"
            and goal.get("required_depth") == "shallow"
            and completion.get("can_synthesize") is True
        )

    def _goal_satisfied_response(
        self,
        state: RCAState,
        completion: dict[str, Any],
        *,
        observation: str | None = None,
        anomaly_signals: list[str] | None = None,
        discovered_entities: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        reason = completion.get("reason") or "The requested answer goal is already satisfied."
        message = observation or "当前问题是浅层列表查询，目标结果已找到，不再继续深挖。"
        return {
            "session_id": state.session_id,
            "graph_id": state.graph_id,
            "state": "GOAL_SATISFIED",
            "is_terminal": False,
            "next_actions": [],
            "context": {
                "current_entity_type": state.current_entity.type if state.current_entity else None,
                "current_entity_id": state.current_entity.id if state.current_entity else None,
                "step_count": state.step_count,
                "observation": message,
                "answer_goal": state.answer_goal,
                "action_guidance": {
                    "principle": "The shallow enumeration goal is complete; synthesize current evidence instead of executing more actions.",
                    "prioritized_actions": [],
                    "preferred_actions_on_current_entity": [],
                    "active_cause_branch": None,
                    "active_gaps": [],
                    "deprioritize": [],
                    "jump_policy": "Do not jump; synthesize the collected list evidence.",
                },
                "stop_guidance": completion,
                "cause_tree_summary": completion.get("cause_tree_summary", {}),
            },
            "steps": [s.model_dump() for s in state.reasoning_trace],
            "answer": "",
            "available_actions": [],
            "observation": message,
            "anomaly_signals": anomaly_signals or [],
            "discovered_entities": discovered_entities or [],
            "answer_goal": state.answer_goal,
            "action_guidance": {
                "principle": "The shallow enumeration goal is complete; synthesize current evidence instead of executing more actions.",
                "prioritized_actions": [],
                "preferred_actions_on_current_entity": [],
                "active_cause_branch": None,
                "active_gaps": [],
                "deprioritize": [],
                "jump_policy": "Do not jump; synthesize the collected list evidence.",
            },
            "stop_guidance": completion,
            "cause_tree_summary": completion.get("cause_tree_summary", {}),
            "executed_actions_on_current_entity": [],
            "blocked_repeat_actions": [],
            "force_turn": "synthesize_current_evidence",
            "goal_satisfied": True,
            "goal_satisfied_reason": reason,
        }

    @staticmethod
    def _auto_pick_frontier_entity(state: RCAState):
        for entity in frontier_mgr.get_top_frontier(state, 10):
            if state.current_entity and entity.id == state.current_entity.id:
                continue
            if entity.id in state.exhausted_entities:
                continue
            return entity
        return None

    def _session_response(self, state: RCAState, available: list) -> dict[str, Any]:
        filter_info = filter_available_actions(state, available)
        available = filter_info["available_actions"]
        goal_guidance = build_goal_guidance(state, available)
        if self._should_hard_stop(state, goal_guidance["stop_guidance"]):
            return self._goal_satisfied_response(state, goal_guidance["stop_guidance"])
        return {
            "session_id": state.session_id,
            "graph_id": state.graph_id,
            "state": "ACTIVE",
            "is_terminal": False,
            "next_actions": [a.name for a in available],
            "context": {
                "current_entity_type": state.current_entity.type if state.current_entity else None,
                "current_entity_id": state.current_entity.id if state.current_entity else None,
                "step_count": state.step_count,
                "question_intent": state.question_intent,
                "answer_goal": goal_guidance["answer_goal"],
                "action_guidance": goal_guidance["action_guidance"],
                "stop_guidance": goal_guidance["stop_guidance"],
                "cause_tree_summary": goal_guidance["cause_tree_summary"],
            },
            "steps": [s.model_dump() for s in state.reasoning_trace],
            "answer": "",
            "available_actions": [
                {"name": a.name, "description": a.description}
                for a in available
            ],
            "answer_goal": goal_guidance["answer_goal"],
            "action_guidance": goal_guidance["action_guidance"],
            "stop_guidance": goal_guidance["stop_guidance"],
            "cause_tree_summary": goal_guidance["cause_tree_summary"],
            "executed_actions_on_current_entity": filter_info["executed_actions_on_current_entity"],
            "blocked_repeat_actions": filter_info["blocked_repeat_actions"],
        }
