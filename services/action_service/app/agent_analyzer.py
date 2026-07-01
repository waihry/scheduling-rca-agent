from __future__ import annotations

from copy import deepcopy
from typing import Any
from uuid import uuid4

from .graph_builder import OrderDelayGraphBuilder
from .neo4j_client import Neo4jGraphStore
from .schemas import AgentStep, AnalyzeQuestionResponse


class OrderDelayAgentAnalyzer:
    """Rule-guided ReAct orchestrator for the order-delay RCA demo.

    The demo still runs deterministically from the backend, but every step is
    selected from a toolbox based on the current observation instead of a hard
    coded state transition table. The same tool list can later be exposed to
    NekoClaw for LLM-driven tool choice.
    """

    MAX_STEPS = 24

    TOOLS: dict[str, str] = {
        "start_rca_session": "创建一次根因分析会话，记录问题、task_id、问题类型假设和初始假设。",
        "inspect_existing_graph": "检查当前 task 对应的 Neo4j 知识图谱是否已经构建。",
        "read_graph_schema_summary": "读取当前图谱里的实体类型、关系类型和数量，判断图谱是否支持分析。",
        "get_task_cost_profile": "读取 task 的完整成本结构，不只读取 delay_cost。",
        "compare_task_cost_components": "比较各成本项占比，判断主要成本驱动项。",
        "find_orders_in_task": "查询当前 task 关联的订单，限定后续调查范围。",
        "find_delay_cost_orders": "只查询真正和延期成本明细关联的订单，即 HAS_DELAY_COST_FOR。",
        "find_late_delivery_orders": "查询当前 task 下存在晚交或 delay_days > 0 的订单。",
        "find_uncovered_orders": "查询需求量大于交付量的订单，只说明覆盖异常，不直接等于延期成本根因。",
        "inspect_order_deliveries": "查询目标订单在当前 task 下的交付关系、交付数量、晚交数量和 delay_days。",
        "trace_order_items": "沿订单需求关系追踪订单直接需求的成品物料。",
        "inspect_item_bom_materials": "查询成品物料的 BOM 输入物料。",
        "calculate_bom_material_requirements": "根据订单需求量和 BOM 单耗计算上游原料需求量。",
        "inspect_material_shortage": "结合原料需求、库存、替代可用量和任务产出判断原料短缺。",
        "inspect_item_inventory": "查询关键成品和原料的库存数量。",
        "inspect_item_supply_summary": "查询关键物料的订单需求、库存和当前 task 产出概况。",
        "inspect_item_substitutions": "查询物料主数据中的可替代关系。",
        "inspect_task_substitution_results": "查询当前 task 中实际发生的替代执行结果。",
        "inspect_item_production": "查询关键物料在当前 task 中是否存在生产关系和产出数量。",
        "inspect_item_resources": "查询关键物料可使用的设备和工装关系。",
        "inspect_related_logs": "查询与当前 task 和关键物料相关的业务日志，作为辅助证据。",
        "diagnose_task_data_presence": "检查 SQLite 原始库中当前 task 的关键表记录是否存在。",
        "diagnose_cost_mapping": "诊断成本字段是否写入 Task 节点以及图谱成本关系是否完整。",
        "synthesize_root_cause": "只基于本会话已经查过的 observation 和 evidence 汇总根因结论。",
    }

    def __init__(self, builder: OrderDelayGraphBuilder, graph_store: Neo4jGraphStore) -> None:
        self.builder = builder
        self.graph_store = graph_store
        self.sessions: dict[str, dict[str, Any]] = {}

    def start_session(self, question: str, task_id: int, order_code: str | None = None) -> dict[str, Any]:
        session_id = str(uuid4())
        graph_id = self.builder.graph_id(task_id, None)
        question_type = self._question_type(question)
        session = {
            "session_id": session_id,
            "question": question,
            "task_id": task_id,
            "order_code": None,
            "graph_id": graph_id,
            "state": "INITIAL",
            "context": {
                "graph_id": graph_id,
                "task_id": task_id,
                "order_code": None,
                "question": question,
                "question_type_hint": question_type,
            },
            "steps": [],
            "answer": "",
        }
        self.sessions[session_id] = session
        return self.public_session(session)

    def public_session(self, session: dict[str, Any]) -> dict[str, Any]:
        next_action = self._decide_next_action(session)
        return {
            "session_id": session["session_id"],
            "graph_id": session["graph_id"],
            "state": session["state"],
            "is_terminal": session["state"] in {"COMPLETED", "NO_GRAPH", "INSUFFICIENT_EVIDENCE"},
            "next_actions": [next_action] if next_action else [],
            "context": deepcopy(session["context"]),
            "steps": deepcopy(session["steps"]),
            "answer": session.get("answer", ""),
        }

    def get_session(self, session_id: str) -> dict[str, Any]:
        return self.public_session(self._session(session_id))

    def run_next_step(self, session_id: str, requested_action: str | None = None) -> dict[str, Any]:
        session = self._session(session_id)
        if session["state"] in {"COMPLETED", "NO_GRAPH", "INSUFFICIENT_EVIDENCE"}:
            return self.public_session(session)
        action = requested_action or self._decide_next_action(session)
        if not action:
            return self.public_session(session)
        if action not in self.TOOLS:
            raise ValueError(f"unknown RCA tool: {action}")
        self._run_tool(session, action)
        return self.public_session(session)

    def analyze(self, question: str, task_id: int, order_code: str | None = None) -> AnalyzeQuestionResponse:
        session_info = self.start_session(question, task_id, None)
        session_id = session_info["session_id"]
        for _ in range(self.MAX_STEPS):
            session_info = self.run_next_step(session_id)
            if session_info["is_terminal"]:
                break

        session = self._session(session_id)
        query_result = self.builder.query(task_id, None)
        summary = dict(query_result.summary)
        context = session["context"]
        summary.update(
            {
                "session_id": session_id,
                "agent_state": session["state"],
                "graph_ready": bool(context.get("graph_ready")),
                "delay_cost": self._effective_cost(context, "delay_cost"),
                "delay_order_count": len(context.get("delay_cost_orders", [])),
                "late_order_count": len(context.get("late_delivery_orders", [])),
                "uncovered_order_count": len(context.get("uncovered_orders", [])),
                "affected_item_count": len(context.get("item_codes", [])),
                "agent_step_count": len(session["steps"]),
            }
        )
        return AnalyzeQuestionResponse(
            session_id=session_id,
            graph_id=session["graph_id"],
            state=session["state"],
            answer=session.get("answer", ""),
            steps=[AgentStep(**step) for step in session["steps"]],
            evidence_paths=query_result.paths,
            nodes=query_result.nodes,
            edges=query_result.edges,
            context=deepcopy(context),
            summary=summary,
        )

    def list_tools(self) -> list[dict[str, Any]]:
        return [{"name": name, "description": description} for name, description in self.TOOLS.items()]

    def _session(self, session_id: str) -> dict[str, Any]:
        if session_id not in self.sessions:
            raise ValueError(f"unknown RCA session: {session_id}")
        return self.sessions[session_id]

    def _run_tool(self, session: dict[str, Any], action: str) -> None:
        from_state = session["state"]
        thought = self._thought_for_action(session, action)
        result = getattr(self, f"_tool_{action}")(session)
        session["context"].update(result.get("context", {}))
        session["state"] = result.get("to_state") or action.upper()
        next_action = self._decide_next_action(session)
        next_decision = self._next_decision(session, next_action)
        self._record_step(
            session,
            from_state=from_state,
            to_state=session["state"],
            thought=thought,
            action=action,
            result=result,
            next_decision=next_decision,
        )

    def _record_step(
        self,
        session: dict[str, Any],
        from_state: str,
        to_state: str,
        thought: str,
        action: str,
        result: dict[str, Any],
        next_decision: str,
    ) -> None:
        context = session["context"]
        snapshot = {
            "graph_ready": context.get("graph_ready"),
            "question_type_hint": context.get("question_type_hint"),
            "dominant_cost_type": context.get("cost_rank", {}).get("dominant_cost_type"),
            "delay_cost": self._effective_cost(context, "delay_cost"),
            "delay_order_count": len(context.get("delay_cost_orders", [])),
            "late_order_count": len(context.get("late_delivery_orders", [])),
            "uncovered_order_count": len(context.get("uncovered_orders", [])),
            "item_codes": context.get("item_codes", []),
            "material_codes": context.get("material_codes", []),
        }
        session["steps"].append(
            {
                "step": len(session["steps"]) + 1,
                "from_state": from_state,
                "to_state": to_state,
                "thought": thought,
                "action": action,
                "tool_description": self.TOOLS[action],
                "action_input": result.get("action_input", {}),
                "status": result.get("status", "ok"),
                "observation": result.get("observation", ""),
                "facts": result.get("facts", {}),
                "evidence_ids": [item for item in result.get("evidence_ids", []) if item],
                "missing_evidence": result.get("missing_evidence", []),
                "recommended_followups": result.get("recommended_followups", []),
                "next_decision": next_decision,
                "context_snapshot": snapshot,
            }
        )

    def _decide_next_action(self, session: dict[str, Any]) -> str | None:
        done = {step["action"] for step in session["steps"]}
        context = session["context"]
        if "start_rca_session" not in done:
            return "start_rca_session"
        if "inspect_existing_graph" not in done:
            return "inspect_existing_graph"
        if context.get("graph_ready") is False:
            return None
        if "read_graph_schema_summary" not in done:
            return "read_graph_schema_summary"
        if "get_task_cost_profile" not in done:
            return "get_task_cost_profile"
        if "compare_task_cost_components" not in done:
            return "compare_task_cost_components"

        delay_cost = self._effective_cost(context, "delay_cost")
        if delay_cost <= 0 and context.get("question_type_hint") in {"delay_rca", "cost_rca"}:
            if "diagnose_cost_mapping" not in done:
                return "diagnose_cost_mapping"
            return "synthesize_root_cause" if "synthesize_root_cause" not in done else None

        if "find_orders_in_task" not in done:
            return "find_orders_in_task"
        if delay_cost > 0 and "find_delay_cost_orders" not in done:
            return "find_delay_cost_orders"
        if "find_late_delivery_orders" not in done:
            return "find_late_delivery_orders"
        if "find_uncovered_orders" not in done:
            return "find_uncovered_orders"

        order_codes = self._analysis_order_codes(context)
        if order_codes and "inspect_order_deliveries" not in done:
            return "inspect_order_deliveries"
        if order_codes and "trace_order_items" not in done:
            return "trace_order_items"

        item_codes = context.get("item_codes", [])
        if item_codes and "inspect_item_bom_materials" not in done:
            return "inspect_item_bom_materials"
        if context.get("bom") and "calculate_bom_material_requirements" not in done:
            return "calculate_bom_material_requirements"
        if context.get("material_requirements") and "inspect_material_shortage" not in done:
            return "inspect_material_shortage"

        all_item_codes = self._all_item_codes(context)
        if all_item_codes and "inspect_item_inventory" not in done:
            return "inspect_item_inventory"
        if all_item_codes and "inspect_item_supply_summary" not in done:
            return "inspect_item_supply_summary"
        if all_item_codes and "inspect_item_substitutions" not in done:
            return "inspect_item_substitutions"
        if all_item_codes and "inspect_task_substitution_results" not in done:
            return "inspect_task_substitution_results"
        if item_codes and "inspect_item_production" not in done:
            return "inspect_item_production"
        if item_codes and "inspect_item_resources" not in done:
            return "inspect_item_resources"
        if all_item_codes and "inspect_related_logs" not in done:
            return "inspect_related_logs"
        if "synthesize_root_cause" not in done:
            return "synthesize_root_cause"
        return None

    def _tool_start_rca_session(self, session: dict[str, Any]) -> dict[str, Any]:
        hint = session["context"]["question_type_hint"]
        hypotheses = ["需要先确认图谱是否已构建", "需要先读取 task 成本结构"]
        if hint == "delay_rca":
            hypotheses.append("若 delay_cost > 0，需要验证延期成本明细订单和晚交交付证据是否闭合")
        return self._tool_result(
            session,
            action_input={"question": session["question"], "task_id": session["task_id"], "order_code": None},
            observation=f"已创建会话，问题类型初判为 {hint}。",
            facts={"question_type_hint": hint, "initial_hypotheses": hypotheses},
            context={"initial_hypotheses": hypotheses},
            recommended_followups=["inspect_existing_graph"],
        )

    def _tool_inspect_existing_graph(self, session: dict[str, Any]) -> dict[str, Any]:
        nodes, edges = self.graph_store.read_graph(session["graph_id"])
        graph_ready = bool(nodes)
        return self._tool_result(
            session,
            to_state="GRAPH_READY" if graph_ready else "NO_GRAPH",
            action_input={"graph_id": session["graph_id"]},
            status="ok" if graph_ready else "no_data",
            observation=f"Neo4j 中找到 {len(nodes)} 个节点、{len(edges)} 条关系。" if graph_ready else "未找到该 task 的知识图谱，请先构建知识图谱。",
            facts={"node_count": len(nodes), "edge_count": len(edges), "graph_ready": graph_ready},
            context={"graph_ready": graph_ready, "node_count": len(nodes), "edge_count": len(edges)},
            missing_evidence=[] if graph_ready else ["GraphNode"],
            recommended_followups=["read_graph_schema_summary"] if graph_ready else ["build_order_delay_graph"],
        )

    def _tool_read_graph_schema_summary(self, session: dict[str, Any]) -> dict[str, Any]:
        summary = self.graph_store.read_graph_schema_summary(session["graph_id"])
        node_types = summary.get("node_types", {})
        relation_types = summary.get("relation_types", {})
        observation = f"实体类型：{self._format_counts(node_types)}；关系类型：{self._format_counts(relation_types)}。"
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"]},
            observation=observation,
            facts=summary,
            context={"schema_summary": summary},
            recommended_followups=["get_task_cost_profile"],
        )

    def _tool_get_task_cost_profile(self, session: dict[str, Any]) -> dict[str, Any]:
        profile = self.graph_store.get_task_cost_profile(session["graph_id"], session["task_id"])
        if not profile:
            return self._tool_result(
                session,
                status="no_data",
                action_input={"graph_id": session["graph_id"], "task_id": session["task_id"]},
                observation="未在 Task 节点上读取到成本结构。",
                missing_evidence=["Task.cost_*", "biz_cost_result"],
                recommended_followups=["diagnose_cost_mapping"],
            )
        costs = profile["effective_costs"]
        observation = (
            f"读取到成本结构：delay={costs.get('delay_cost')}, setup={costs.get('setup_cost')}, "
            f"holding={costs.get('holding_cost')}, substitution={costs.get('substitution_cost')}, "
            f"production={costs.get('production_cost')}, total={costs.get('total_cost')}。"
        )
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"]},
            observation=observation,
            facts=profile,
            context={"cost_profile": profile, "cost": profile.get("raw_cost", {})},
            evidence_ids=profile.get("evidence_ids", []),
            recommended_followups=["compare_task_cost_components"],
        )

    def _tool_compare_task_cost_components(self, session: dict[str, Any]) -> dict[str, Any]:
        rank = self.graph_store.compare_task_cost_components(session["graph_id"], session["task_id"])
        cost_rank = rank.get("cost_rank", [])
        observation = "；".join(
            f"{row['type']}={row['value']}({row['ratio']:.1%})" for row in cost_rank if row.get("value", 0) > 0
        ) or "未发现大于 0 的成本项。"
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"]},
            observation=f"成本占比排序：{observation}",
            facts=rank,
            context={"cost_rank": rank},
            recommended_followups=["find_orders_in_task"],
        )

    def _tool_find_orders_in_task(self, session: dict[str, Any]) -> dict[str, Any]:
        orders = self.graph_store.find_orders_in_task(session["graph_id"], session["task_id"])
        codes = [row.get("order_code") for row in orders if row.get("order_code")]
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"]},
            status="ok" if orders else "no_data",
            observation=f"当前 task 关联订单：{', '.join(codes)}。" if codes else "未找到当前 task 关联订单。",
            facts={"orders": orders},
            context={"task_orders": orders},
            evidence_ids=[edge for row in orders for edge in row.get("evidence_ids", []) if edge],
            missing_evidence=[] if orders else ["EVALUATES_ORDER", "DELIVERS_ORDER", "HAS_DELAY_COST_FOR"],
            recommended_followups=["find_delay_cost_orders", "find_late_delivery_orders"],
        )

    def _tool_find_delay_cost_orders(self, session: dict[str, Any]) -> dict[str, Any]:
        rows = self.graph_store.find_delay_cost_orders(session["graph_id"], session["task_id"])
        observation = self._describe_delay_cost_orders(rows)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"]},
            status="ok" if rows else "no_data",
            observation=observation,
            facts={"orders": rows},
            context={"delay_cost_orders": rows},
            evidence_ids=[edge for row in rows for edge in row.get("delay_cost_edge_ids", []) if edge],
            missing_evidence=[] if rows else ["HAS_DELAY_COST_FOR"],
            recommended_followups=["find_late_delivery_orders", "inspect_order_deliveries"],
        )

    def _tool_find_late_delivery_orders(self, session: dict[str, Any]) -> dict[str, Any]:
        rows = self.graph_store.find_late_delivery_orders(session["graph_id"], session["task_id"])
        observation = self._describe_late_orders(rows)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"]},
            status="ok" if rows else "no_data",
            observation=observation,
            facts={"orders": rows},
            context={"late_delivery_orders": rows},
            evidence_ids=[edge for row in rows for edge in row.get("delivery_edge_ids", []) if edge],
            missing_evidence=[] if rows else ["DELIVERS_ORDER.is_late", "DELIVERS_ORDER.delay_days"],
            recommended_followups=["inspect_order_deliveries"],
        )

    def _tool_find_uncovered_orders(self, session: dict[str, Any]) -> dict[str, Any]:
        rows = self.graph_store.find_uncovered_orders(session["graph_id"], session["task_id"])
        observation = self._describe_uncovered_orders(rows)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"]},
            status="ok" if rows else "no_data",
            observation=observation,
            facts={"orders": rows, "warning": "订单未覆盖只能说明覆盖异常，不能直接证明延期成本。"},
            context={"uncovered_orders": rows},
            evidence_ids=[edge for row in rows for edge in row.get("evidence_ids", []) if edge],
            recommended_followups=["inspect_order_deliveries"],
        )

    def _tool_inspect_order_deliveries(self, session: dict[str, Any]) -> dict[str, Any]:
        order_codes = self._analysis_order_codes(session["context"])
        rows = self.graph_store.inspect_order_deliveries(session["graph_id"], session["task_id"], order_codes)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"], "order_codes": order_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_deliveries(rows),
            facts={"deliveries": rows},
            context={"analysis_order_codes": order_codes, "deliveries": rows},
            evidence_ids=[delivery.get("edge_id") for row in rows for delivery in row.get("deliveries", []) if delivery.get("edge_id")],
            missing_evidence=[] if rows else ["DELIVERS_ORDER"],
            recommended_followups=["trace_order_items"],
        )

    def _tool_trace_order_items(self, session: dict[str, Any]) -> dict[str, Any]:
        order_codes = self._analysis_order_codes(session["context"])
        rows = self.graph_store.trace_order_items(session["graph_id"], session["task_id"], order_codes, self.builder.settings.max_items_per_order)
        item_codes = self._item_codes(rows)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"], "order_codes": order_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_item_trace(rows),
            facts={"item_trace": rows},
            context={"item_trace": rows, "item_codes": item_codes},
            evidence_ids=[f"item:{code}" for code in item_codes],
            missing_evidence=[] if item_codes else ["DEMANDS_ITEM"],
            recommended_followups=["inspect_item_bom_materials"],
        )

    def _tool_inspect_item_bom_materials(self, session: dict[str, Any]) -> dict[str, Any]:
        item_codes = session["context"].get("item_codes", [])
        rows = self.graph_store.inspect_item_bom_materials(session["graph_id"], item_codes)
        material_codes = self._material_codes(rows)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "item_codes": item_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_bom(rows),
            facts={"bom": rows},
            context={"bom": rows, "material_codes": material_codes},
            evidence_ids=[f"item:{code}" for code in material_codes],
            missing_evidence=[] if rows else ["REQUIRES_MATERIAL"],
            recommended_followups=["calculate_bom_material_requirements"] if rows else ["inspect_item_supply_summary"],
        )

    def _tool_calculate_bom_material_requirements(self, session: dict[str, Any]) -> dict[str, Any]:
        order_codes = self._analysis_order_codes(session["context"])
        rows = self.graph_store.calculate_bom_material_requirements(session["graph_id"], session["task_id"], order_codes)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"], "order_codes": order_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_material_requirements(rows),
            facts={"material_requirements": rows},
            context={"material_requirements": rows},
            evidence_ids=[row.get("bom_edge_id") for row in rows if row.get("bom_edge_id")],
            recommended_followups=["inspect_material_shortage"],
        )

    def _tool_inspect_material_shortage(self, session: dict[str, Any]) -> dict[str, Any]:
        rows = self.graph_store.inspect_material_shortage(session["graph_id"], session["task_id"], session["context"].get("material_requirements", []))
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"]},
            status="ok" if rows else "no_data",
            observation=self._describe_material_shortage(rows),
            facts={"material_shortage": rows},
            context={"material_shortage": rows},
            evidence_ids=[row.get("evidence_id") for row in rows if row.get("evidence_id")],
            recommended_followups=["inspect_item_inventory", "inspect_task_substitution_results"],
        )

    def _tool_inspect_item_inventory(self, session: dict[str, Any]) -> dict[str, Any]:
        item_codes = self._all_item_codes(session["context"])
        rows = self.graph_store.inspect_item_inventory(session["graph_id"], item_codes)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "item_codes": item_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_inventory(rows),
            facts={"inventory": rows},
            context={"inventory": rows},
            evidence_ids=[row.get("evidence_id") for row in rows if row.get("evidence_id")],
            recommended_followups=["inspect_item_supply_summary"],
        )

    def _tool_inspect_item_supply_summary(self, session: dict[str, Any]) -> dict[str, Any]:
        item_codes = self._all_item_codes(session["context"])
        rows = self.graph_store.inspect_item_supply(session["graph_id"], session["task_id"], item_codes)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"], "item_codes": item_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_supply(rows),
            facts={"supply": rows},
            context={"supply": rows},
            evidence_ids=[row.get("evidence_id") for row in rows if row.get("evidence_id")],
            recommended_followups=["inspect_item_substitutions", "inspect_item_production"],
        )

    def _tool_inspect_item_substitutions(self, session: dict[str, Any]) -> dict[str, Any]:
        item_codes = self._all_item_codes(session["context"])
        rows = self.graph_store.inspect_item_substitutions(session["graph_id"], item_codes)
        substitute_codes = self._substitute_codes(rows)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "item_codes": item_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_substitutions(rows),
            facts={"substitutions": rows},
            context={"substitutions": rows, "substitute_codes": substitute_codes},
            evidence_ids=[f"item:{code}" for code in substitute_codes],
            recommended_followups=["inspect_task_substitution_results"],
        )

    def _tool_inspect_task_substitution_results(self, session: dict[str, Any]) -> dict[str, Any]:
        item_codes = self._all_item_codes(session["context"])
        rows = self.graph_store.inspect_task_substitution_results(session["graph_id"], session["task_id"], item_codes)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"], "item_codes": item_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_task_substitutions(rows),
            facts={"task_substitution_results": rows},
            context={"task_substitution_results": rows},
            evidence_ids=[row.get("evidence_id") for row in rows if row.get("evidence_id")],
            recommended_followups=["inspect_item_production"],
        )

    def _tool_inspect_item_production(self, session: dict[str, Any]) -> dict[str, Any]:
        item_codes = session["context"].get("item_codes", [])
        rows = self.graph_store.inspect_item_production(session["graph_id"], session["task_id"], item_codes)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"], "item_codes": item_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_production(rows),
            facts={"production": rows},
            context={"production": rows},
            evidence_ids=[row.get("production_id") for row in rows if row.get("production_id")],
            recommended_followups=["inspect_item_resources"],
        )

    def _tool_inspect_item_resources(self, session: dict[str, Any]) -> dict[str, Any]:
        item_codes = session["context"].get("item_codes", [])
        rows = self.graph_store.inspect_item_resources(session["graph_id"], item_codes)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "item_codes": item_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_resources(rows),
            facts={"resources": rows},
            context={"resources": rows},
            recommended_followups=["inspect_related_logs"],
        )

    def _tool_inspect_related_logs(self, session: dict[str, Any]) -> dict[str, Any]:
        item_codes = self._all_item_codes(session["context"])
        rows = self.graph_store.inspect_related_logs(session["graph_id"], session["task_id"], item_codes)
        return self._tool_result(
            session,
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"], "item_codes": item_codes},
            status="ok" if rows else "no_data",
            observation=self._describe_logs(rows),
            facts={"logs": rows},
            context={"logs": rows},
            evidence_ids=[row.get("log_id") for row in rows if row.get("log_id")],
            recommended_followups=["synthesize_root_cause"],
        )

    def _tool_diagnose_task_data_presence(self, session: dict[str, Any]) -> dict[str, Any]:
        task_id = session["task_id"]
        repo = self.builder.repo
        facts = {
            "algorithm_task": 1 if repo.fetch_task(task_id) else 0,
            "biz_cost_result": 1 if repo.fetch_task_cost(task_id) else 0,
            "biz_delay_cost": len(repo.fetch_delay_cost_rows(task_id)),
            "biz_order_delivery_result": len(repo.fetch_task_delivery_rows(task_id)),
            "biz_machine_production_result": len(repo.fetch_task_production_rows(task_id)),
            "biz_item_substitution_result": len(repo.fetch_task_substitution_results(task_id)),
            "business_log": len(repo.fetch_task_logs(task_id)),
        }
        return self._tool_result(
            session,
            action_input={"task_id": task_id},
            observation=f"SQLite 原始数据存在性：{self._format_counts(facts)}。",
            facts=facts,
            context={"data_presence": facts},
            recommended_followups=["diagnose_cost_mapping"],
        )

    def _tool_diagnose_cost_mapping(self, session: dict[str, Any]) -> dict[str, Any]:
        task_cost = self.builder.repo.fetch_task_cost(session["task_id"])
        graph_cost = self.graph_store.get_task_cost(session["graph_id"], session["task_id"])
        facts = {"sqlite_cost_exists": bool(task_cost), "graph_task_exists": bool(graph_cost), "sqlite_cost": task_cost, "graph_task": graph_cost}
        missing = []
        if not task_cost:
            missing.append("biz_cost_result")
        if not graph_cost:
            missing.append("Task")
        return self._tool_result(
            session,
            status="ok" if not missing else "inconsistent",
            action_input={"graph_id": session["graph_id"], "task_id": session["task_id"]},
            observation="SQLite 与图谱成本字段已检查。" if not missing else f"成本映射存在缺失：{', '.join(missing)}。",
            facts=facts,
            context={"cost_diagnosis": facts},
            missing_evidence=missing,
            recommended_followups=["synthesize_root_cause"],
        )

    def _tool_synthesize_root_cause(self, session: dict[str, Any]) -> dict[str, Any]:
        answer = self._build_answer(session)
        session["answer"] = answer
        return self._tool_result(
            session,
            to_state="COMPLETED",
            action_input={"question": session["question"]},
            observation=answer,
            facts={"final_root_cause": answer},
            context={"final_root_cause": answer},
        )

    def _tool_result(
        self,
        session: dict[str, Any],
        action_input: dict[str, Any],
        observation: str,
        status: str = "ok",
        to_state: str | None = None,
        facts: dict[str, Any] | None = None,
        context: dict[str, Any] | None = None,
        evidence_ids: list[str] | None = None,
        missing_evidence: list[str] | None = None,
        recommended_followups: list[str] | None = None,
    ) -> dict[str, Any]:
        return {
            "to_state": to_state,
            "status": status,
            "action_input": action_input,
            "observation": observation,
            "facts": facts or {},
            "context": context or {},
            "evidence_ids": evidence_ids or [],
            "missing_evidence": missing_evidence or [],
            "recommended_followups": recommended_followups or [],
        }

    def _thought_for_action(self, session: dict[str, Any], action: str) -> str:
        context = session["context"]
        if action == "find_delay_cost_orders":
            return "已确认 task 存在延期成本，因此优先查找真正的延期成本明细订单，而不是把未覆盖订单直接当成根因。"
        if action == "find_uncovered_orders":
            return "在延期成本和晚交证据之后，再辅助检查订单覆盖异常，用于区分现象和根因。"
        if action == "calculate_bom_material_requirements":
            return "已经查到 BOM 关系，需要把订单需求量和 BOM 单耗相乘，才能严谨判断上游物料缺口。"
        if action == "inspect_material_shortage":
            return "已经得到上游物料需求量，继续用库存、替代可用量和任务产出来验证是否真的短缺。"
        if action == "synthesize_root_cause":
            return "已经完成当前证据链的关键查询，开始只基于已查询事实生成结论。"
        if action == "diagnose_cost_mapping":
            return "成本证据不完整或与问题不一致，先进入数据映射诊断，避免强行给出业务根因。"
        if action == "inspect_order_deliveries":
            return "已确定调查订单范围，继续验证这些订单在当前 task 下的交付关系和晚交证据。"
        if action == "trace_order_items":
            return "交付和成本证据已定位到订单，继续追踪这些订单需求的成品物料。"
        if action == "inspect_item_production":
            return "已经定位关键成品物料，检查当前 task 是否安排了对应生产产出。"
        if action == "inspect_related_logs":
            return "结构化图谱证据已查询完毕，再读取业务日志作为辅助解释。"
        return self.TOOLS[action]

    def _next_decision(self, session: dict[str, Any], next_action: str | None) -> str:
        if not next_action:
            return "没有新的工具需要调用，本轮推理结束。"
        context = session["context"]
        if next_action == "find_delay_cost_orders":
            return "下一步查询 HAS_DELAY_COST_FOR，确认延期成本是否能闭合到具体订单。"
        if next_action == "find_late_delivery_orders":
            return "下一步检查晚交交付证据，用于验证延期成本是否由交付逾期支撑。"
        if next_action == "find_uncovered_orders":
            return "下一步辅助检查订单覆盖情况，但该结果不会被直接当作延期成本根因。"
        if next_action == "inspect_order_deliveries":
            return f"下一步围绕订单 {', '.join(self._analysis_order_codes(context))} 查询交付明细。"
        if next_action == "trace_order_items":
            return "下一步从订单追踪到成品物料，缩小物料侧调查范围。"
        if next_action == "inspect_item_bom_materials":
            return "下一步查询关键成品物料的 BOM 输入物料，判断是否存在上游约束。"
        if next_action == "calculate_bom_material_requirements":
            return "下一步计算 BOM 原料需求量，避免只用库存或全局需求做粗略推断。"
        if next_action == "inspect_material_shortage":
            return "下一步验证 BOM 原料是否短缺。"
        if next_action == "synthesize_root_cause":
            return "下一步汇总已查询证据，生成根因分析结论。"
        return f"下一步调用 {next_action}：{self.TOOLS[next_action]}"

    def _build_answer(self, session: dict[str, Any]) -> str:
        context = session["context"]
        question = session["question"]
        delay_cost = self._effective_cost(context, "delay_cost")
        delay_orders = context.get("delay_cost_orders", [])
        late_orders = context.get("late_delivery_orders", [])
        uncovered_orders = context.get("uncovered_orders", [])
        material_shortages = [row for row in context.get("material_shortage", []) if row.get("is_shortage")]
        task_subs = context.get("task_substitution_results", [])
        production = context.get("production", [])
        logs = context.get("logs", [])

        lines = [f"问题：{question}"]
        lines.append(f"已确认成本结构：effective_delay_cost={delay_cost:g}，主成本项={context.get('cost_rank', {}).get('dominant_cost_type') or '未识别'}。")
        if delay_orders:
            lines.append("已确认延期成本订单：" + "；".join(f"{r.get('order_code')} 延期成本={r.get('order_delay_cost')}" for r in delay_orders))
        else:
            lines.append("未查到 HAS_DELAY_COST_FOR 延期成本订单，因此不能把订单覆盖异常直接解释为延期成本根因。")
        if late_orders:
            lines.append("晚交证据：" + "；".join(f"{r.get('order_code')} 晚交数量={r.get('late_quantity')}，最大延期天数={r.get('max_delay_days')}" for r in late_orders))
        if uncovered_orders:
            lines.append("覆盖异常辅助证据：" + "；".join(f"{r.get('order_code')} 缺口={r.get('shortage_quantity')}" for r in uncovered_orders[:5]))
        if material_shortages:
            top = material_shortages[:8]
            lines.append("上游物料短缺证据：" + "；".join(f"{r.get('material_item_code')} 缺口={r.get('shortage_quantity')}" for r in top))
        else:
            lines.append("本轮未形成明确的 BOM 原料短缺闭合证据。")
        if task_subs:
            lines.append("替代执行证据：" + "；".join(f"{r.get('original_item_code')}->{r.get('substitute_item_code')} 数量={r.get('substitute_quantity')}" for r in task_subs[:5]))
        else:
            lines.append("未查到当前 task 的实际替代执行记录。")
        if production:
            lines.append("生产证据：" + "；".join(f"{r.get('item_code')} 在 {r.get('machine_code')} 产出 {r.get('produced_quantity')}" for r in production[:8]))
        else:
            lines.append("未查到关键成品物料在当前 task 中的生产产出关系。")
        if logs:
            lines.append("日志辅助证据：" + "；".join(str(row.get("text") or row.get("label") or row.get("log_id")) for row in logs[:3]))
        else:
            lines.append("未查到可辅助解释本轮关键物料的业务日志。")

        if delay_cost > 0 and delay_orders and late_orders:
            lines.append("结论：当前延期成本首先由延期成本明细订单与晚交交付证据共同支撑；若同时存在 BOM 原料短缺或无生产产出，则这些是更上游的候选原因。")
        elif delay_cost > 0 and delay_orders:
            lines.append("结论：延期成本可以闭合到具体订单，但晚交或上游原因证据仍不充分，需要继续检查交付字段、生产和物料侧数据。")
        elif delay_cost <= 0:
            lines.append("结论：当前图谱没有证明该 task 存在大于 0 的延期成本，应优先检查成本数据映射或问题中的 task_id 是否正确。")
        else:
            lines.append("结论：当前证据不足以形成延期成本根因闭合，不能直接把欠交或库存不足作为最终原因。")
        return "\n".join(lines)

    @staticmethod
    def _question_type(question: str) -> str:
        text = question.lower()
        if "延误" in question or "延期" in question or "delay" in text:
            return "delay_rca"
        if "成本" in question or "cost" in text:
            return "cost_rca"
        if "替代" in question or "substitution" in text:
            return "substitution_rca"
        if "换型" in question or "setup" in text:
            return "setup_rca"
        return "unknown"

    @staticmethod
    def _effective_cost(context: dict[str, Any], key: str) -> float:
        profile = context.get("cost_profile") or {}
        return float((profile.get("effective_costs") or {}).get(key) or 0)

    @staticmethod
    def _analysis_order_codes(context: dict[str, Any]) -> list[str]:
        groups = [
            context.get("delay_cost_orders", []),
            context.get("late_delivery_orders", []),
            context.get("task_orders", []),
        ]
        codes: list[str] = []
        for group in groups:
            for row in group:
                code = row.get("order_code")
                if code and str(code) not in codes:
                    codes.append(str(code))
            if codes:
                return codes
        return []

    @staticmethod
    def _item_codes(item_trace: list[dict[str, Any]]) -> list[str]:
        codes: list[str] = []
        for row in item_trace:
            for item in row.get("items", []):
                code = item.get("item_code")
                if code and str(code) not in codes:
                    codes.append(str(code))
        return codes

    @staticmethod
    def _material_codes(bom: list[dict[str, Any]]) -> list[str]:
        codes: list[str] = []
        for row in bom:
            for material in row.get("materials", []):
                code = material.get("item_code")
                if code and str(code) not in codes:
                    codes.append(str(code))
        return codes

    @staticmethod
    def _substitute_codes(substitutions: list[dict[str, Any]]) -> list[str]:
        codes: list[str] = []
        for row in substitutions:
            for item in row.get("substitutes", []):
                code = item.get("substitute_item_code")
                if code and str(code) not in codes:
                    codes.append(str(code))
        return codes

    @classmethod
    def _all_item_codes(cls, context: dict[str, Any]) -> list[str]:
        codes: list[str] = []
        for group in (context.get("item_codes", []), context.get("material_codes", []), context.get("substitute_codes", [])):
            for code in group:
                if code and str(code) not in codes:
                    codes.append(str(code))
        return codes

    @staticmethod
    def _format_counts(values: dict[str, Any]) -> str:
        if not values:
            return "无"
        return "，".join(f"{key}={value}" for key, value in values.items())

    @staticmethod
    def _describe_delay_cost_orders(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到 HAS_DELAY_COST_FOR 延期成本订单。"
        return "；".join(f"{row.get('order_code')}：延期成本={row.get('order_delay_cost')}，晚交数量={row.get('late_quantity')}，最大延期天数={row.get('max_delay_days')}" for row in rows)

    @staticmethod
    def _describe_late_orders(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到 is_late=true 或 delay_days>0 的交付订单。"
        return "；".join(f"{row.get('order_code')}：晚交数量={row.get('late_quantity')}，最大延期天数={row.get('max_delay_days')}" for row in rows)

    @staticmethod
    def _describe_uncovered_orders(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未发现需求量大于交付量的订单覆盖异常。"
        return "；".join(f"{row.get('order_code')}：需求={row.get('required_quantity')}，交付={row.get('delivered_quantity')}，缺口={row.get('shortage_quantity')}" for row in rows[:8])

    @staticmethod
    def _describe_deliveries(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到目标订单在当前 task 下的 DELIVERS_ORDER 交付关系。"
        return "；".join(f"{row.get('order_code')}：交付={row.get('delivered_quantity')}，晚交={row.get('late_quantity')}，最大延期天数={row.get('max_delay_days')}" for row in rows)

    @staticmethod
    def _describe_item_trace(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未从订单追踪到 DEMANDS_ITEM 物料需求。"
        parts = []
        for row in rows:
            items = ", ".join(str(item.get("item_code")) for item in row.get("items", []) if item.get("item_code"))
            parts.append(f"{row.get('order_code')} -> [{items or '无物料'}]")
        return "；".join(parts)

    @staticmethod
    def _describe_bom(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到关键成品物料的 BOM 输入物料关系。"
        parts = []
        for row in rows:
            materials = ", ".join(str(item.get("item_code")) for item in row.get("materials", []) if item.get("item_code"))
            parts.append(f"{row.get('item_code')} -> [{materials or '无'}]")
        return "；".join(parts)

    @staticmethod
    def _describe_material_requirements(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未计算出 BOM 原料需求。"
        top = sorted(rows, key=lambda row: float(row.get("material_required_quantity") or 0), reverse=True)[:8]
        return "；".join(f"{row.get('finished_item_code')} 需要 {row.get('material_item_code')}={row.get('material_required_quantity')}" for row in top)

    @staticmethod
    def _describe_material_shortage(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未得到原料短缺检查结果。"
        top = rows[:8]
        return "；".join(
            f"{row.get('material_item_code')}：需求={row.get('required_quantity')}，库存={row.get('inventory_quantity')}，替代可用={row.get('substitute_available_quantity')}，任务产出={row.get('task_produced_quantity')}，缺口={row.get('shortage_quantity')}"
            for row in top
        )

    @staticmethod
    def _describe_inventory(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到关键物料库存属性。"
        return "；".join(f"{row.get('item_code')}：库存={row.get('inventory_quantity')}" for row in rows[:12])

    @staticmethod
    def _describe_supply(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到关键物料的供应概况。"
        return "；".join(
            f"{row.get('item_code')}：订单需求={row.get('global_order_quantity')}，库存={row.get('inventory_quantity')}，任务产出={row.get('task_produced_quantity')}"
            for row in rows[:12]
        )

    @staticmethod
    def _describe_substitutions(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到关键物料的替代主数据关系。"
        parts = []
        for row in rows:
            substitutes = ", ".join(str(item.get("substitute_item_code")) for item in row.get("substitutes", []) if item.get("substitute_item_code"))
            parts.append(f"{row.get('item_code')} -> [{substitutes or '无'}]")
        return "；".join(parts)

    @staticmethod
    def _describe_task_substitutions(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到当前 task 的实际替代执行关系。"
        return "；".join(f"{row.get('original_item_code')} -> {row.get('substitute_item_code')}，数量={row.get('substitute_quantity')}" for row in rows[:8])

    @staticmethod
    def _describe_production(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到关键成品物料在当前 task 中的 PRODUCES_ITEM 生产关系。"
        return "；".join(f"{row.get('item_code')} 在 {row.get('machine_code')} 产出 {row.get('produced_quantity')}" for row in rows[:8])

    @staticmethod
    def _describe_resources(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到关键物料关联的设备或工装资源。"
        parts = []
        for row in rows:
            machines = ", ".join(row.get("machines", [])) or "无"
            tools = ", ".join(row.get("tools", [])) or "无"
            parts.append(f"{row.get('item_code')}：设备=[{machines}]，工装=[{tools}]")
        return "；".join(parts)

    @staticmethod
    def _describe_logs(rows: list[dict[str, Any]]) -> str:
        if not rows:
            return "未找到相关 BusinessLog 业务日志。"
        return "；".join(str(row.get("text") or row.get("label") or row.get("log_id")) for row in rows[:5])
