"""Task 实体 actions。

每个 handler 签名：(state, current_entity, arguments) -> ActionResult
"""

from __future__ import annotations

from typing import Any

from .action_registry import register
from ..ontology.action_schemas import ActionResult, EdgeRef, EntityRef, EvidenceRef
from ..ontology.core_entities import EntityType
from ..ontology.core_relations import RelationType
from ..graph.evidence_projection import entity_ref, edge_ref, evidence_ref
from ..state.rca_state import RCAState


def _make_result(
    action_name: str,
    *,
    status: str = "ok",
    observation: str = "",
    new_entities: list[EntityRef] | None = None,
    new_edges: list[EdgeRef] | None = None,
    evidence: list[EvidenceRef] | None = None,
    anomaly_labels: list[dict] | None = None,
    possible_hypotheses: list[dict] | None = None,
    missing_evidence: list[str] | None = None,
    recommended_focus: list[EntityRef] | None = None,
    recommended_followups: list[str] | None = None,
    decision_hints: list[dict[str, Any]] | None = None,
) -> ActionResult:
    return ActionResult(
        action_name=action_name,
        status=status,  # type: ignore[arg-type]
        observation=observation,
        new_entities=new_entities or [],
        new_edges=new_edges or [],
        evidence=evidence or [],
        anomaly_labels=anomaly_labels or [],
        possible_hypotheses=possible_hypotheses or [],
        missing_evidence=missing_evidence or [],
        recommended_focus=recommended_focus or [],
        recommended_followups=recommended_followups or [],
        decision_hints=decision_hints or [],
    )


# ═══════════════════════════════════════════════════════════════
# Action handlers
# ═══════════════════════════════════════════════════════════════


def _remember_order_context(state: RCAState, entity: EntityRef) -> None:
    code = entity.key.get("order_code")
    if code and code not in state.active_order_codes:
        state.active_order_codes.append(str(code))
    if entity.id not in state.active_order_ids:
        state.active_order_ids.append(entity.id)


def inspect_cost_profile(state: RCAState, current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    """读取 Task 节点的完整成本属性。"""
    from ..graph.graph_queries import GraphQueryExecutor
    # GraphQueryExecutor 由 gateway 在调用时注入到 arguments 或通过应用上下文获取
    executor: GraphQueryExecutor = arguments.get("_executor")  # type: ignore[assignment]
    profile = executor.get_task_cost_profile(state.graph_id, state.task_id)  # type: ignore[arg-type]

    if not profile:
        return _make_result(
            "inspect_cost_profile",
            status="no_data",
            observation="未在 Task 节点上读取到成本结构。",
            missing_evidence=["Task.cost_*", "biz_cost_result"],
            recommended_followups=["diagnose_cost_mapping"],
        )

    costs = profile["effective_costs"]
    rank_str = "；".join(
        f"{row['type']}={row['value']:.1f}" for row in profile["cost_rank"] if row["value"] > 0
    ) or "无正成本项"
    dominant = profile.get("dominant_cost_type")
    observation = (
        f"Task {state.task_id} 成本结构：{rank_str}。"
        f"主要成本驱动项：{dominant or '未识别'}。"
    )

    # 更新当前实体的 summary
    current_entity.summary.update(costs)

    ev = evidence_ref(
        evidence_type="node",
        description=f"Task {state.task_id} 成本结构：{rank_str}",
        evidence_id=f"evidence:task-cost:{state.task_id}",
        source="task:{task_id}".format(task_id=state.task_id),
        source_table=profile.get("source", {}).get("source_table"),
        source_row_id=profile.get("source", {}).get("source_row_id"),
        entity_ids=[current_entity.id],
        facts=costs,
    )

    anomaly_labels = []
    if costs.get("delay_cost", 0) > 0:
        anomaly_labels.append({"anomaly_type": "DelayCostPresent", "severity": costs["delay_cost"]})
    if costs.get("substitution_cost", 0) > 0:
        anomaly_labels.append({"anomaly_type": "SubstitutionCostPresent", "severity": costs["substitution_cost"]})
    if dominant == "setup_cost":
        anomaly_labels.append({"anomaly_type": "SetupCostDominant", "severity": costs.get("setup_cost", 0)})

    return _make_result(
        "inspect_cost_profile",
        observation=observation,
        evidence=[ev],
        anomaly_labels=anomaly_labels,
        recommended_followups=["list_delay_cost_orders", "list_related_orders", "list_late_delivery_orders"],
    )


def list_related_orders(state: RCAState, current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    rows = executor.list_related_orders(state.graph_id, state.task_id)

    if not rows:
        return _make_result(
            "list_related_orders",
            status="no_data",
            observation="未找到当前 Task 关联的订单。",
            missing_evidence=["EVALUATES_ORDER", "DELIVERS_ORDER", "HAS_DELAY_COST_FOR"],
        )

    entities: list[EntityRef] = []
    edges: list[EdgeRef] = []
    for row in rows:
        code = row.get("order_code")
        order_entity = entity_ref(EntityType.ORDER, code)
        order_entity.summary["relations"] = row.get("relations", [])
        _remember_order_context(state, order_entity)
        entities.append(order_entity)
        for edge_data in row.get("edges", []):
            edges.append(edge_ref(
                current_entity.id,
                edge_data.get("relation", ""),
                order_entity.id,
                edge_id=edge_data.get("edge_id"),
                properties=edge_data.get("properties", {}),
            ))

    observation = f"当前 Task 关联 {len(entities)} 个订单：{', '.join(e.key.get('order_code', '') for e in entities)}。"

    return _make_result(
        "list_related_orders",
        observation=observation,
        new_entities=entities,
        new_edges=edges,
        recommended_focus=entities[:5],
        recommended_followups=["list_delay_cost_orders", "list_late_delivery_orders", "list_uncovered_orders"],
    )


def list_delay_cost_orders(state: RCAState, current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    rows = executor.list_delay_cost_orders(state.graph_id, state.task_id)

    if not rows:
        return _make_result(
            "list_delay_cost_orders",
            status="no_data",
            observation="未找到 HAS_DELAY_COST_FOR 延期成本订单。",
            missing_evidence=["HAS_DELAY_COST_FOR"],
        )

    entities: list[EntityRef] = []
    edges: list[EdgeRef] = []
    evidence_list: list[EvidenceRef] = []
    for row in rows:
        code = row.get("order_code")
        backlog_cost = float(row.get("backlog_cost") or 0)
        delayed_quantity = float(row.get("delayed_quantity") or 0)
        delay_days = float(row.get("delay_days") or 0)
        delay_cost = float(row.get("calculated_delay_cost") or 0)
        if delay_cost <= 0 and delayed_quantity > 0 and delay_days > 0 and backlog_cost > 0:
            delay_cost = delayed_quantity * delay_days * backlog_cost
        order_entity = entity_ref(
            EntityType.ORDER, code,
            summary={
                "backlog_cost": backlog_cost,
                "delay_cost": delay_cost,
                "computed_delay_cost": delay_cost,
                "delayed_quantity": delayed_quantity,
                "delay_days": delay_days,
            }
        )
        order_entity.visual["severity"] = "critical" if delay_cost > 0 else "warning"
        _remember_order_context(state, order_entity)
        entities.append(order_entity)

        edge = edge_ref(
            current_entity.id, RelationType.HAS_DELAY_COST_FOR, order_entity.id,
            edge_id=row.get("cost_edge_id"),
            properties=row.get("cost_edge", {}),
        )
        edges.append(edge)

        ev = evidence_ref(
            "edge", f"订单 {code} 延期成本={delay_cost}",
            evidence_id=f"evidence:delay-cost:{state.task_id}:{code}",
            source="HAS_DELAY_COST_FOR",
            entity_ids=[order_entity.id], edge_ids=[edge.id] if edge.id else [],
            facts={
                "backlog_cost": backlog_cost,
                "delayed_quantity": delayed_quantity,
                "delay_days": delay_days,
                "computed_delay_cost": delay_cost,
            },
        )
        evidence_list.append(ev)

    codes = ", ".join(e.key["order_code"] for e in entities)
    observation = f"找到 {len(entities)} 个延期成本订单：{codes}。"

    return _make_result(
        "list_delay_cost_orders",
        observation=observation,
        new_entities=entities,
        new_edges=edges,
        evidence=evidence_list,
        recommended_focus=entities[:5],
        recommended_followups=["inspect_order_deliveries", "inspect_order_delay_cost"],
    )


def list_late_delivery_orders(state: RCAState, current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    rows = executor.list_late_delivery_orders(state.graph_id, state.task_id)

    if not rows:
        return _make_result(
            "list_late_delivery_orders",
            status="no_data",
            observation="未找到 is_late=true 或 delay_days>0 的交付订单。",
            missing_evidence=["DELIVERS_ORDER.is_late"],
        )

    entities: list[EntityRef] = []
    edges: list[EdgeRef] = []
    for row in rows:
        code = row.get("order_code")
        order_entity = entity_ref(
            EntityType.ORDER, code,
            summary={"late_quantity": row.get("late_quantity", 0), "max_delay_days": row.get("max_delay_days", 0)}
        )
        order_entity.visual["severity"] = "critical" if float(row.get("max_delay_days", 0)) > 0 else "warning"
        _remember_order_context(state, order_entity)
        entities.append(order_entity)

    codes = ", ".join(e.key["order_code"] for e in entities)
    observation = f"找到 {len(entities)} 个晚交订单：{codes}。"

    return _make_result(
        "list_late_delivery_orders",
        observation=observation,
        new_entities=entities,
        new_edges=edges,
        recommended_focus=entities[:5],
        recommended_followups=["inspect_order_deliveries"],
    )


def list_uncovered_orders(state: RCAState, current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    rows = executor.list_uncovered_orders(state.graph_id, state.task_id)

    if not rows:
        return _make_result(
            "list_uncovered_orders",
            status="no_data",
            observation="未发现需求量大于交付量的订单覆盖异常。",
        )

    entities: list[EntityRef] = []
    evidence_list: list[EvidenceRef] = []
    for row in rows:
        code = row.get("order_code")
        shortage = float(row.get("shortage_quantity", 0))
        order_entity = entity_ref(
            EntityType.ORDER, code,
            summary={"shortage_quantity": shortage, "required_quantity": row.get("required_quantity", 0),
                     "delivered_quantity": row.get("delivered_quantity", 0)}
        )
        order_entity.visual["severity"] = "critical"
        entities.append(order_entity)

        ev = evidence_ref(
            "edge",
            f"订单 {code} 覆盖缺口={shortage}",
            evidence_id=f"evidence:uncovered:{state.task_id}:{code}",
            source="EVALUATES_ORDER + DELIVERS_ORDER",
            entity_ids=[order_entity.id],
            facts={"shortage_quantity": shortage},
        )
        evidence_list.append(ev)

    codes = ", ".join(e.key["order_code"] for e in entities)
    observation = (
        f"找到 {len(entities)} 个未覆盖订单：{codes}。"
        f"注意：订单未覆盖只能说明覆盖异常，不能直接证明延期成本。"
    )

    return _make_result(
        "list_uncovered_orders",
        observation=observation,
        new_entities=entities,
        evidence=evidence_list,
        possible_hypotheses=[{"type": "OrderNotCovered", "severity": "high"}],
        recommended_focus=entities[:5],
        recommended_followups=["rank_order_items", "calculate_order_coverage_gap"],
    )


def list_task_delivery_relations(state: RCAState, current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    rows = executor.list_task_delivery_relations(state.graph_id, state.task_id)

    if not rows:
        return _make_result(
            "list_task_delivery_relations",
            status="no_data",
            observation="未找到 Task 的 DELIVERS_ORDER 交付关系。",
            missing_evidence=["DELIVERS_ORDER"],
        )

    edges: list[EdgeRef] = []
    for row in rows:
        for delivery in row.get("delivery_edges", []):
            props = delivery if isinstance(delivery, dict) else {}
            edges.append(edge_ref(
                current_entity.id,
                RelationType.DELIVERS_ORDER,
                row.get("order_id", ""),
                properties=props,
                source_table=props.get("source_table"),
                source_row_id=props.get("source_row_id"),
            ))

    observation = f"找到 {len(edges)} 条 DELIVERS_ORDER 交付关系。"
    return _make_result(
        "list_task_delivery_relations",
        observation=observation,
        new_edges=edges,
        recommended_followups=["inspect_order_deliveries"],
    )


def list_task_production_relations(state: RCAState, current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    if not arguments.get("allow_full_task_scan"):
        return _make_result(
            "list_task_production_relations",
            status="rejected",
            observation=(
                "Task-level full production scan is disabled because it can exceed Neo4j transaction memory. "
                "First locate the delayed order item, then use inspect_item_production and machine-level actions."
            ),
            missing_evidence=["scoped item production evidence"],
            recommended_followups=["inspect_order_demand", "rank_order_items", "inspect_item_production"],
        )
    executor = arguments.get("_executor")
    rows = executor.list_task_production_relations(state.graph_id, state.task_id)

    if not rows:
        return _make_result(
            "list_task_production_relations",
            status="no_data",
            observation="未找到 Task 的生产关系链。",
            missing_evidence=["PRODUCES_ON", "PRODUCES_ITEM"],
        )

    machine_entities: dict[str, EntityRef] = {}
    item_entities: dict[str, EntityRef] = {}
    edges: list[EdgeRef] = []

    for row in rows:
        m_code = row.get("machine_code")
        i_code = row.get("item_code")
        if m_code and m_code not in machine_entities:
            machine_entities[m_code] = entity_ref(EntityType.MACHINE, m_code,
                summary={"produced_quantity": float(row.get("produced_quantity", 0))})
        if i_code and i_code not in item_entities:
            item_entities[i_code] = entity_ref(EntityType.ITEM, i_code)

        for prod_edge in row.get("production_edges", []):
            edges.append(edge_ref(
                f"machine:{m_code}",
                RelationType.PRODUCES_ITEM,
                f"item:{i_code}",
                properties=prod_edge if isinstance(prod_edge, dict) else {},
            ))

    observation = f"找到 {len(machine_entities)} 台机器、{len(item_entities)} 个物料的生产关系。"
    return _make_result(
        "list_task_production_relations",
        observation=observation,
        new_entities=list(machine_entities.values()) + list(item_entities.values()),
        new_edges=edges,
        recommended_focus=list(machine_entities.values())[:5],
        recommended_followups=["inspect_item_production", "inspect_machine_production_sequence"],
    )


def list_task_substitution_relations(state: RCAState, current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    rows = executor.list_task_substitution_relations(state.graph_id, state.task_id)

    if not rows:
        return _make_result(
            "list_task_substitution_relations",
            status="no_data",
            observation="未找到当前 Task 的实际替代执行记录。",
        )

    entities: list[EntityRef] = []
    edges: list[EdgeRef] = []
    for row in rows:
        original = row.get("original_item_code")
        substitute = row.get("substitute_item_code")
        if original:
            e = entity_ref(EntityType.ITEM, original)
            e.summary["substituted_by"] = substitute
            entities.append(e)
        if substitute:
            e2 = entity_ref(EntityType.ITEM, substitute)
            entities.append(e2)
        edges.append(edge_ref(
            f"item:{original}",
            RelationType.SUBSTITUTED_BY_IN_TASK,
            f"item:{substitute}",
            edge_id=row.get("evidence_id"),
            properties=row.get("substitution_edge", {}),
        ))

    observation = f"找到 {len(rows)} 条任务替代执行记录。"
    return _make_result(
        "list_task_substitution_relations",
        observation=observation,
        new_entities=entities,
        new_edges=edges,
        recommended_followups=["inspect_item_substitutions"],
    )


def inspect_task_logs(state: RCAState, current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    rows = executor.inspect_task_logs(state.graph_id, state.task_id)

    if not rows:
        return _make_result(
            "inspect_task_logs",
            status="no_data",
            observation="未找到当前 Task 的业务日志。",
        )

    log_entities: list[EntityRef] = []
    evidence_list: list[EvidenceRef] = []
    for row in rows:
        log_id = str(row.get("log_id", ""))
        log_entity = entity_ref(EntityType.BUSINESS_LOG, log_id,
            label=f"Log {log_id}",
            summary={"type": row.get("log_type", ""), "text": str(row.get("log_text", ""))[:200]}
        )
        log_entities.append(log_entity)
        evidence_list.append(evidence_ref(
            "node",
            f"日志 {log_id}: {str(row.get('log_text', ''))[:100]}",
            evidence_id=f"evidence:log:{state.task_id}:{log_id}",
            source="HAS_LOG",
            entity_ids=[log_entity.id],
            facts={"log_type": row.get("log_type"), "log_text": row.get("log_text")},
        ))

    # 也检查日志中提到的物料
    mentions = executor.inspect_task_log_mentions(state.graph_id, state.task_id)
    item_entities: list[EntityRef] = []
    for m in mentions:
        item_code = m.get("item_code")
        if item_code:
            item_entities.append(entity_ref(EntityType.ITEM, item_code))

    observation = f"找到 {len(log_entities)} 条业务日志" + (f"，提到 {len(item_entities)} 个物料" if item_entities else "") + "。"

    return _make_result(
        "inspect_task_logs",
        observation=observation,
        new_entities=log_entities + item_entities,
        evidence=evidence_list,
        recommended_focus=item_entities[:3],
        recommended_followups=["inspect_log_detail"],
    )


# ── 注册所有 action ──

register("inspect_cost_profile", inspect_cost_profile)
register("list_related_orders", list_related_orders)
register("list_delay_cost_orders", list_delay_cost_orders)
register("list_late_delivery_orders", list_late_delivery_orders)
register("list_uncovered_orders", list_uncovered_orders)
register("list_task_delivery_relations", list_task_delivery_relations)
register("list_task_production_relations", list_task_production_relations)
register("list_task_substitution_relations", list_task_substitution_relations)
register("inspect_task_logs", inspect_task_logs)
