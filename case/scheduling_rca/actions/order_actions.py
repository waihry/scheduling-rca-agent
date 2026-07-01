"""Order 实体 actions。"""

from __future__ import annotations

from typing import Any

from .action_registry import register
from ..ontology.action_schemas import ActionResult, EdgeRef, EntityRef, EvidenceRef
from ..ontology.core_entities import EntityType
from ..ontology.core_relations import RelationType
from ..graph.evidence_projection import entity_ref, edge_ref, evidence_ref
from .task_actions import _make_result, _remember_order_context


def inspect_order_demand(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    _remember_order_context(state, current_entity)
    rows = executor.inspect_order_demand(state.graph_id, current_entity.id)

    if not rows:
        return _make_result(
            "inspect_order_demand",
            status="no_data",
            observation=f"未找到订单 {current_entity.key.get('order_code')} 的 DEMANDS_ITEM 需求关系。",
            missing_evidence=["DEMANDS_ITEM"],
        )

    item_entities: list[EntityRef] = []
    edges: list[EdgeRef] = []
    for row in rows:
        item_code = row.get("item_code")
        qty = float(row.get("required_quantity", 0))
        item_entity = entity_ref(EntityType.ITEM, item_code,
            summary={"required_quantity": qty})
        item_entities.append(item_entity)
        edges.append(edge_ref(
            current_entity.id,
            RelationType.DEMANDS_ITEM,
            item_entity.id,
            properties=row.get("edge_properties", {}),
            source_table=row.get("source_table"),
            source_row_id=row.get("source_row_id"),
        ))

    observation = f"订单 {current_entity.key.get('order_code')} 需求 {len(item_entities)} 个物料。"
    return _make_result(
        "inspect_order_demand",
        observation=observation,
        new_entities=item_entities,
        new_edges=edges,
        recommended_focus=item_entities[:5],
        recommended_followups=["rank_order_items", "inspect_item_inventory"],
    )


def inspect_order_deliveries(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    order_code = current_entity.key.get("order_code", "")
    _remember_order_context(state, current_entity)
    rows = executor.inspect_order_deliveries(
        state.graph_id,
        f"task:{state.task_id}",
        current_entity.id,
        order_code,
    )

    if not rows:
        return _make_result(
            "inspect_order_deliveries",
            status="no_data",
            observation=f"未找到订单 {order_code} 在当前 Task 下的 DELIVERS_ORDER 交付关系。",
            missing_evidence=["DELIVERS_ORDER"],
        )

    evidence_list: list[EvidenceRef] = []
    for row in rows:
        delivered = float(row.get("delivered_quantity", 0))
        late = float(row.get("late_quantity", 0))
        delay = float(row.get("max_delay_days", 0))
        current_entity.summary.update({
            "delivered_quantity": delivered,
            "late_quantity": late,
            "max_delay_days": delay,
        })
        for delivery in row.get("deliveries", []):
            props = delivery if isinstance(delivery, dict) else {}
            evidence_list.append(evidence_ref(
                "edge",
                f"交付：qty={props.get('quantity', 0)}, is_late={props.get('is_late', False)}",
                evidence_id=f"evidence:delivery:{state.task_id}:{order_code}",
                source="DELIVERS_ORDER",
                source_table=props.get("source_table"),
                source_row_id=props.get("source_row_id"),
                entity_ids=[current_entity.id],
                facts=props,
            ))

    observation = f"订单 {order_code}：交付量={delivered}, 晚交量={late}, 最大延期天数={delay}。"

    anomaly_labels = []
    if delay > 0:
        anomaly_labels.append({"anomaly_type": "LateDelivery", "severity": delay})

    return _make_result(
        "inspect_order_deliveries",
        observation=observation,
        evidence=evidence_list,
        anomaly_labels=anomaly_labels,
        recommended_followups=["calculate_order_coverage_gap", "trace_order_items" if False else "inspect_order_demand"],
    )


def inspect_order_delay_cost(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    _remember_order_context(state, current_entity)
    # 复用 Task 层的查询
    rows = executor.list_delay_cost_orders(state.graph_id, state.task_id)
    order_code = current_entity.key.get("order_code", "")

    matched = [r for r in rows if r.get("order_code") == order_code]
    if not matched:
        return _make_result(
            "inspect_order_delay_cost",
            status="no_data",
            observation=f"订单 {order_code} 没有 HAS_DELAY_COST_FOR 延期成本关系。",
        )

    row = matched[0]
    backlog_cost = float(row.get("backlog_cost") or 0)
    delayed_quantity = float(row.get("delayed_quantity") or 0)
    delay_days = float(row.get("delay_days") or 0)
    delay_cost = float(row.get("calculated_delay_cost") or 0)
    if delay_cost <= 0 and delayed_quantity > 0 and delay_days > 0 and backlog_cost > 0:
        delay_cost = delayed_quantity * delay_days * backlog_cost
    current_entity.summary.update({
        "backlog_cost": backlog_cost,
        "delayed_quantity": delayed_quantity,
        "delay_days": delay_days,
        "computed_delay_cost": delay_cost,
        "delay_cost": delay_cost,
    })
    ev = evidence_ref(
        "edge",
        f"订单 {order_code} 延期成本：backlog_cost={row.get('backlog_cost')}, delayed_quantity={row.get('delayed_quantity')}, delay_days={row.get('delay_days')}",
        evidence_id=f"evidence:order-delay-cost:{state.task_id}:{order_code}",
        source="HAS_DELAY_COST_FOR",
        entity_ids=[current_entity.id],
        facts={
            "backlog_cost": backlog_cost,
            "delayed_quantity": delayed_quantity,
            "delay_days": delay_days,
            "computed_delay_cost": delay_cost,
        },
    )

    observation = f"订单 {order_code} 延期成本：{delay_cost}（延期数量={row.get('delayed_quantity')}, 延期天数={row.get('delay_days')}）。"

    observation = f"订单 {order_code} 延期成本={delay_cost}（晚交量={delayed_quantity}, 延期天数={delay_days}, 延期单价={backlog_cost}）。"

    return _make_result(
        "inspect_order_delay_cost",
        observation=observation,
        evidence=[ev],
        anomaly_labels=[{
            "anomaly_type": "DelayCostPresent",
            "severity": delay_cost,
            "facts": {
                "order_code": order_code,
                "backlog_cost": backlog_cost,
                "delayed_quantity": delayed_quantity,
                "delay_days": delay_days,
                "computed_delay_cost": delay_cost,
            },
        }] if delay_cost > 0 else [],
    )


def calculate_order_coverage_gap(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    _remember_order_context(state, current_entity)
    row = executor.calculate_order_coverage_gap(
        state.graph_id,
        f"task:{state.task_id}",
        current_entity.id,
    )

    if not row:
        return _make_result(
            "calculate_order_coverage_gap",
            status="no_data",
            observation=f"无法计算订单 {current_entity.key.get('order_code')} 的覆盖缺口。",
        )

    required = float(row.get("required_quantity", 0))
    delivered = float(row.get("delivered_quantity", 0))
    gap = float(row.get("coverage_gap", 0))

    current_entity.summary.update({
        "required_quantity": required,
        "delivered_quantity": delivered,
        "coverage_gap": gap,
    })

    anomaly_labels = []
    if gap > 0:
        anomaly_labels.append({
            "anomaly_type": "OrderNotCovered",
            "severity": gap,
            "facts": {"required_quantity": required, "delivered_quantity": delivered, "shortage_quantity": gap},
        })

    ev = evidence_ref(
        "summary",
        f"订单 {current_entity.key.get('order_code')} 覆盖缺口={gap}（需求={required}, 交付={delivered}）",
        evidence_id=f"evidence:coverage-gap:{state.task_id}:{current_entity.key.get('order_code')}",
        source="EVALUATES_ORDER + DELIVERS_ORDER",
        entity_ids=[current_entity.id],
        facts={"required_quantity": required, "delivered_quantity": delivered, "coverage_gap": gap},
    )

    observation = f"订单覆盖缺口：需求={required}, 交付={delivered}, 缺口={gap}。"

    return _make_result(
        "calculate_order_coverage_gap",
        observation=observation,
        evidence=[ev],
        anomaly_labels=anomaly_labels,
        recommended_followups=["rank_order_items"] if gap > 0 else [],
    )


def rank_order_items(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    _remember_order_context(state, current_entity)
    rows = executor.inspect_order_demand(state.graph_id, current_entity.id)

    if not rows:
        return _make_result(
            "rank_order_items",
            status="no_data",
            observation=f"订单 {current_entity.key.get('order_code')} 没有需求物料。",
        )

    # 按需求量降序排列
    sorted_rows = sorted(rows, key=lambda r: float(r.get("required_quantity", 0)), reverse=True)
    entities: list[EntityRef] = []
    for row in sorted_rows[:10]:
        item_code = row.get("item_code")
        qty = float(row.get("required_quantity", 0))
        item_entity = entity_ref(EntityType.ITEM, item_code, summary={"required_quantity": qty})
        entities.append(item_entity)

    top_desc = "；".join(f"{e.key['item_code']}={e.summary['required_quantity']}" for e in entities[:5])
    observation = f"订单 {current_entity.key.get('order_code')} 需求量 Top-{len(entities[:5])} 物料：{top_desc}。"

    return _make_result(
        "rank_order_items",
        observation=observation,
        new_entities=entities,
        recommended_focus=entities[:3],
        recommended_followups=["inspect_item_inventory", "inspect_item_production", "inspect_item_bom_materials"],
    )


def diagnose_delivery_mapping(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    # 使用 SQL binding 诊断交付映射
    sql_executor = arguments.get("_sql_executor")
    rows, evidence_list = sql_executor.execute_with_evidence(
        "order.check_delivery_mapping",
        {"task_id": state.task_id},
        evidence_prefix="delivery-mapping",
        description=f"Task {state.task_id} 交付映射诊断",
    )

    if not rows:
        return _make_result(
            "diagnose_delivery_mapping",
            status="no_data",
            observation="无法执行交付映射诊断。",
        )

    row = rows[0]
    matched = int(row.get("matched_original_codes", 0))
    total = int(row.get("delivery_order_codes", 0))
    observation = f"交付映射诊断：{total} 个交付组中 {matched} 个可以直接匹配原始订单号。"

    anomaly_labels = []
    if matched < total:
        anomaly_labels.append({"anomaly_type": "DeliveryMappingIssue", "severity": total - matched})

    return _make_result(
        "diagnose_delivery_mapping",
        observation=observation,
        evidence=evidence_list,
        anomaly_labels=anomaly_labels,
    )


# ── 注册 ──

register("inspect_order_demand", inspect_order_demand)
register("inspect_order_deliveries", inspect_order_deliveries)
register("inspect_order_delay_cost", inspect_order_delay_cost)
register("calculate_order_coverage_gap", calculate_order_coverage_gap)
register("rank_order_items", rank_order_items)
register("diagnose_delivery_mapping", diagnose_delivery_mapping)
