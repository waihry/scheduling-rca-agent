"""Item 实体 actions。"""

from __future__ import annotations

import re
from typing import Any

from .action_registry import register
from ..ontology.action_schemas import ActionResult, EdgeRef, EntityRef, EvidenceRef
from ..ontology.core_entities import EntityType
from ..ontology.core_relations import RelationType
from ..graph.evidence_projection import entity_ref, edge_ref, evidence_ref
from .task_actions import _make_result


def _resolve_order_codes(state: "RCAState", arguments: dict[str, Any]) -> list[str]:
    values = arguments.get("order_codes") or state.active_order_codes
    if not values:
        values = [
            entity.key.get("order_code")
            for entity in state.visited_entities.values()
            if entity.type == EntityType.ORDER and entity.key.get("order_code")
        ]
    seen: set[str] = set()
    result: list[str] = []
    for value in values or []:
        code = str(value)
        if code and code not in seen:
            result.append(code)
            seen.add(code)
    return result


def _append_unique_entity(entities: list[EntityRef], entity: EntityRef) -> None:
    if all(existing.id != entity.id for existing in entities):
        entities.append(entity)


def _extract_resource_entities_from_text(text: str) -> list[EntityRef]:
    entities: list[EntityRef] = []
    for machine_code in re.findall(r"machine_\d+", text or ""):
        _append_unique_entity(
            entities,
            entity_ref(EntityType.MACHINE, machine_code, summary={"evidence_source": "business_log"}),
        )
    for tool_code in re.findall(r"tool_\d+", text or ""):
        _append_unique_entity(
            entities,
            entity_ref(EntityType.TOOL, tool_code, summary={"evidence_source": "business_log"}),
        )
    return entities


def _resource_decision_hints(reason: str) -> list[dict[str, Any]]:
    return [
        {
            "hint_type": "candidate_next_branch",
            "branches": ["machine_constraint", "tool_constraint", "process_or_setup_constraint"],
            "reason": reason,
        }
    ]


def inspect_item_inventory(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    row = executor.inspect_item_inventory(state.graph_id, current_entity.id)

    if not row:
        return _make_result(
            "inspect_item_inventory",
            status="no_data",
            observation=f"未找到物料 {current_entity.key.get('item_code')} 的库存属性。",
            missing_evidence=["Item.inventory_quantity"],
        )

    inv_qty = float(row.get("inventory_quantity", 0))
    current_entity.summary["inventory_quantity"] = inv_qty

    ev = evidence_ref(
        "node",
        f"物料 {current_entity.key.get('item_code')} 库存={inv_qty}",
        evidence_id=f"evidence:inventory:{current_entity.key.get('item_code')}",
        source="Item.inventory_quantity",
        entity_ids=[current_entity.id],
        facts={"inventory_quantity": inv_qty, "inventory_rows": row.get("inventory_rows")},
    )

    observation = f"物料 {current_entity.key.get('item_code')}：库存={inv_qty}。"

    return _make_result(
        "inspect_item_inventory",
        observation=observation,
        evidence=[ev],
        recommended_followups=["inspect_item_production"],
    )


def inspect_item_bom_materials(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    rows = executor.inspect_item_bom_materials(state.graph_id, current_entity.id)

    if not rows:
        return _make_result(
            "inspect_item_bom_materials",
            status="no_data",
            observation=f"未找到物料 {current_entity.key.get('item_code')} 的 BOM 输入物料关系。",
            missing_evidence=["REQUIRES_MATERIAL"],
        )

    material_entities: list[EntityRef] = []
    edges: list[EdgeRef] = []
    for row in rows:
        mat_code = row.get("material_item")
        if mat_code:
            mat_entity = entity_ref(EntityType.ITEM, mat_code)
            mat_entity.summary.update({
                "input_quantity": row.get("input_quantity"),
                "output_quantity": row.get("output_quantity"),
                "usage_quantity": row.get("quantity"),
            })
            material_entities.append(mat_entity)
            edges.append(edge_ref(
                current_entity.id,
                RelationType.REQUIRES_MATERIAL,
                mat_entity.id,
                properties=row.get("bom_edge", {}),
            ))

    mat_codes = ", ".join(e.key["item_code"] for e in material_entities)
    observation = f"物料 {current_entity.key.get('item_code')} 的 BOM 输入物料：{mat_codes or '无'}。"

    return _make_result(
        "inspect_item_bom_materials",
        observation=observation,
        new_entities=material_entities,
        new_edges=edges,
        recommended_focus=material_entities[:5],
        recommended_followups=["calculate_bom_material_requirements", "calculate_bom_material_shortage"],
    )


def calculate_bom_material_requirements(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    """根据订单需求量和 BOM 单耗计算上游原料需求量。"""
    executor = arguments.get("_executor")
    # 需要从上下文中获取 order_codes
    order_codes = _resolve_order_codes(state, arguments)
    if not order_codes:
        return _make_result(
            "calculate_bom_material_requirements",
            status="no_data",
            observation="缺少订单范围，无法计算 BOM 原料需求。请先通过 list_related_orders 获取订单列表。",
        )

    # 使用 Neo4j 的 calculate_bom_material_requirements
    rows = executor._store.calculate_bom_material_requirements(state.graph_id, state.task_id, order_codes)  # type: ignore[attr-defined]

    if not rows:
        return _make_result(
            "calculate_bom_material_requirements",
            status="no_data",
            observation="未计算出 BOM 原料需求。",
        )

    state.material_requirements = [dict(row) for row in rows]

    material_entities: dict[str, EntityRef] = {}
    evidence_list: list[EvidenceRef] = []
    for row in rows:
        mat_code = row.get("material_item_code")
        if mat_code and mat_code not in material_entities:
            req_qty = float(row.get("material_required_quantity", 0))
            material_entities[mat_code] = entity_ref(EntityType.ITEM, mat_code,
                summary={"material_required_quantity": req_qty})
        ev = evidence_ref(
            "sql_row",
            f"{row.get('finished_item_code')} 需要 {mat_code}={row.get('material_required_quantity')}",
            evidence_id=f"evidence:bom-req:{state.task_id}:{row.get('finished_item_code')}:{mat_code}",
            source="REQUIRES_MATERIAL + DEMANDS_ITEM",
            facts=dict(row),
        )
        evidence_list.append(ev)

    top_desc = "；".join(
        f"{e.key['item_code']}={e.summary.get('material_required_quantity', 0):.0f}"
        for e in sorted(material_entities.values(), key=lambda x: float(x.summary.get('material_required_quantity', 0)), reverse=True)[:5]
    )
    observation = f"BOM 原料需求量 Top-5：{top_desc}。"

    return _make_result(
        "calculate_bom_material_requirements",
        observation=observation,
        new_entities=list(material_entities.values()),
        evidence=evidence_list,
        recommended_focus=list(material_entities.values())[:5],
        recommended_followups=["calculate_bom_material_shortage"],
    )


def calculate_bom_material_shortage(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    material_requirements = arguments.get("material_requirements") or state.material_requirements

    if not material_requirements:
        return _make_result(
            "calculate_bom_material_shortage",
            status="no_data",
            observation="Missing BOM material requirement data. Run calculate_bom_material_requirements first.",
        )

    rows = executor._store.inspect_material_shortage(state.graph_id, state.task_id, material_requirements)  # type: ignore[attr-defined]
    shortage_rows = [r for r in rows if r.get("is_shortage")]

    evidence_list: list[EvidenceRef] = []
    for row in rows:
        evidence_list.append(evidence_ref(
            "summary",
            (
                f"Material {row.get('material_item_code')}: required={row.get('required_quantity')}, "
                f"inventory={row.get('inventory_quantity')}, substitute={row.get('substitute_available_quantity')}, "
                f"task_produced={row.get('task_produced_quantity')}, shortage={row.get('shortage_quantity')}"
            ),
            evidence_id=f"evidence:shortage:{state.task_id}:{row.get('material_item_code')}",
            source="material_shortage",
            facts=dict(row),
        ))

    anomaly_labels = []
    for row in shortage_rows[:5]:
        anomaly_labels.append({
            "anomaly_type": "MaterialShortage",
            "severity": float(row.get("shortage_quantity", 0)),
            "facts": {
                "material_item_code": row.get("material_item_code"),
                "shortage_quantity": row.get("shortage_quantity"),
            },
        })

    if shortage_rows:
        shortage_desc = "; ".join(
            f"{r.get('material_item_code')} shortage={r.get('shortage_quantity')}"
            for r in shortage_rows[:5]
        )
        observation = f"Found {len(shortage_rows)} material shortage rows: {shortage_desc}."
        followups = ["inspect_item_inventory", "inspect_item_substitutions", "inspect_task_substitution_for_item"]
        hypotheses = [{
            "hypothesis_type": "candidate_cause",
            "cause_branch": "upstream_material_constraint",
            "status": "supported",
            "reason": "BOM material shortage was detected by material shortage calculation.",
            "facts": {"shortage_count": len(shortage_rows)},
        }]
        decision_hints = [{
            "hint_type": "stay_on_branch",
            "branch": "upstream_material_constraint",
            "suggested_actions": followups,
            "reason": "Material shortage exists; verify substitution and inventory details before leaving this branch.",
        }]
    else:
        checked = ", ".join(str(r.get("material_item_code")) for r in rows[:5] if r.get("material_item_code"))
        observation = f"No BOM material shortage found for checked materials: {checked or 'none'}."
        followups = ["inspect_item_production", "inspect_item_resources", "inspect_item_logs"]
        hypotheses = [{
            "hypothesis_type": "ruled_out_cause",
            "cause_branch": "upstream_material_constraint",
            "status": "ruled_out",
            "reason": "BOM material demand is covered; continue with production/resource/tool branches.",
        }]
        decision_hints = _resource_decision_hints(
            "Material shortage was not found, so production timing, machine capacity, tool usage, or setup constraints are higher-value next checks."
        )

    return _make_result(
        "calculate_bom_material_shortage",
        observation=observation,
        evidence=evidence_list,
        anomaly_labels=anomaly_labels,
        possible_hypotheses=hypotheses,
        recommended_followups=followups,
        decision_hints=decision_hints,
    )

def inspect_item_substitutions(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    rows = executor.inspect_item_substitutions(state.graph_id, current_entity.id)

    if not rows:
        return _make_result(
            "inspect_item_substitutions",
            status="no_data",
            observation=f"物料 {current_entity.key.get('item_code')} 没有替代主数据关系。",
        )

    sub_entities: list[EntityRef] = []
    edges: list[EdgeRef] = []
    for row in rows:
        sub_code = row.get("substitute_item_code")
        if sub_code:
            sub_entity = entity_ref(EntityType.ITEM, sub_code)
            sub_entities.append(sub_entity)
            edges.append(edge_ref(
                current_entity.id,
                RelationType.CAN_BE_SUBSTITUTED_BY,
                sub_entity.id,
                properties=row.get("substitution_edge", {}),
            ))

    observation = f"物料 {current_entity.key.get('item_code')} 可替代物料：{', '.join(e.key['item_code'] for e in sub_entities)}。"

    return _make_result(
        "inspect_item_substitutions",
        observation=observation,
        new_entities=sub_entities,
        new_edges=edges,
        recommended_followups=["inspect_task_substitution_for_item"],
    )


def inspect_task_substitution_for_item(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    sql_executor = arguments.get("_sql_executor")
    item_code = current_entity.key.get("item_code", "")
    rows = executor._store.inspect_task_substitution_results(state.graph_id, state.task_id, [item_code])  # type: ignore[attr-defined]
    log_rows: list[dict[str, Any]] = []
    log_evidence: list[EvidenceRef] = []
    if sql_executor:
        log_rows, log_evidence = sql_executor.execute_with_evidence(
            "item.get_task_substitution_logs",
            {"task_id": state.task_id, "item_code": item_code},
            evidence_prefix="substitution-log",
            description=f"物料 {item_code} 的替代触发日志",
        )

    if not rows and not log_rows:
        return _make_result(
            "inspect_task_substitution_for_item",
            status="no_data",
            observation=f"物料 {item_code} 在当前 Task 中没有实际替代执行记录。",
        )

    evidence_list: list[EvidenceRef] = list(log_evidence)
    shortage_facts: list[dict[str, Any]] = []
    for row in rows:
        relation = row.get("relation") if isinstance(row.get("relation"), dict) else {}
        facts = {**dict(row), **relation}
        evidence_list.append(evidence_ref(
            "edge",
            f"替代执行：{row.get('original_item_code')} → {row.get('substitute_item_code')}，数量={row.get('substitute_quantity')}",
            evidence_id=f"evidence:task-sub:{state.task_id}:{item_code}",
            source="SUBSTITUTED_BY_IN_TASK",
            facts=facts,
        ))
        if row.get("shortage_quantity") is not None or relation.get("shortage_quantity") is not None:
            shortage_facts.append(facts)

    for row in log_rows:
        facts = dict(row)
        shortage_facts.append(facts)

    log_desc = ""
    if log_rows:
        log_desc = "；".join(str(row.get("trigger_reason") or row.get("remark") or "") for row in log_rows[:3])
    if rows and log_rows:
        observation = f"物料 {item_code} 发生 {len(rows)} 次替代执行，并找到 {len(log_rows)} 条替代触发日志：{log_desc}。"
    elif rows:
        observation = f"物料 {item_code} 发生 {len(rows)} 次替代执行。"
    else:
        observation = f"物料 {item_code} 未找到图谱替代执行边，但找到 {len(log_rows)} 条替代触发日志：{log_desc}。"

    return _make_result(
        "inspect_task_substitution_for_item",
        observation=observation,
        evidence=evidence_list,
        anomaly_labels=[{
            "anomaly_type": "SubstitutionInsufficient",
            "severity": "medium",
            "facts": shortage_facts[0] if shortage_facts else {},
        }] if shortage_facts else ([{"anomaly_type": "SubstitutionCostPresent"}] if rows else []),
    )


def inspect_item_production(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    rows = executor.inspect_item_production(state.graph_id, current_entity.id, state.task_id)

    if not rows:
        return _make_result(
            "inspect_item_production",
            status="no_data",
            observation=f"物料 {current_entity.key.get('item_code')} 在当前 Task 中没有 PRODUCES_ITEM 生产关系。",
            missing_evidence=["PRODUCES_ITEM"],
        )

    machine_entities: list[EntityRef] = []
    evidence_list: list[EvidenceRef] = []
    for row in rows:
        m_code = row.get("machine_code")
        prod_qty = float(row.get("produced_quantity", 0))
        if m_code:
            machine_entities.append(entity_ref(EntityType.MACHINE, m_code,
                summary={
                    "produced_quantity": prod_qty,
                    "recommendation_score": prod_qty,
                    "candidate_reason": "produced current item in this task",
                }))
        evidence_list.append(evidence_ref(
            "edge",
            f"物料 {current_entity.key.get('item_code')} 在 {m_code} 产出 {prod_qty}",
            evidence_id=f"evidence:production:{state.task_id}:{current_entity.key.get('item_code')}:{m_code}",
            source="PRODUCES_ITEM",
            entity_ids=[current_entity.id],
            facts=dict(row),
        ))

    current_entity.summary["total_produced"] = sum(float(r.get("produced_quantity", 0)) for r in rows)
    observation = f"物料 {current_entity.key.get('item_code')} 在 {len(rows)} 台机器上共产出 {current_entity.summary['total_produced']}。"

    return _make_result(
        "inspect_item_production",
        observation=observation,
        new_entities=machine_entities,
        evidence=evidence_list,
        recommended_focus=machine_entities[:3],
        recommended_followups=["inspect_item_resources", "inspect_item_logs", "inspect_machine_production_sequence"],
        decision_hints=[
            {
                "hint_type": "candidate_next_branch",
                "branches": ["machine_constraint", "process_or_setup_constraint"],
                "candidate_entities": [entity.id for entity in machine_entities[:3]],
                "reason": "The current item has task production records; inspect producing machines for sequence, load, calendar, and switching evidence.",
            }
        ],
    )


def inspect_item_resources(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    row = executor.inspect_item_resources(state.graph_id, current_entity.id)

    if not row:
        return _make_result(
            "inspect_item_resources",
            status="no_data",
            observation=f"物料 {current_entity.key.get('item_code')} 没有设备或工装绑定。",
        )

    machines = [m for m in (row.get("machines") or []) if m]
    tools = [t for t in (row.get("tools") or []) if t]

    machine_entities = [
        entity_ref(EntityType.MACHINE, m, summary={"candidate_reason": "item can run on this machine"})
        for m in machines
    ]
    tool_entities = [
        entity_ref(EntityType.TOOL, t, summary={"candidate_reason": "item requires this tool"})
        for t in tools
    ]

    current_entity.summary["available_machines"] = machines
    current_entity.summary["available_tools"] = tools

    observation = f"物料 {current_entity.key.get('item_code')}：可用设备={machines}，可用工装={tools}。"

    anomaly_labels = []
    if not machines:
        anomaly_labels.append({"anomaly_type": "NoMachineBinding"})
    if not tools:
        anomaly_labels.append({"anomaly_type": "NoToolBinding"})

    return _make_result(
        "inspect_item_resources",
        observation=observation,
        new_entities=machine_entities + tool_entities,
        anomaly_labels=anomaly_labels,
        recommended_focus=(machine_entities[:3] + tool_entities[:3])[:5],
        recommended_followups=["inspect_machine_production_sequence", "inspect_machine_load", "inspect_tool_usage", "inspect_tool_availability"],
        decision_hints=[
            {
                "hint_type": "candidate_next_branch",
                "branches": ["machine_constraint", "tool_constraint"],
                "candidate_entities": [entity.id for entity in (machine_entities[:3] + tool_entities[:3])],
                "reason": "The item has machine/tool bindings; jump to the most relevant resource entity to verify capacity, sequence, and usage.",
            }
        ],
    )


def inspect_item_logs(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    item_code = current_entity.key.get("item_code", "")
    sql_executor = arguments.get("_sql_executor")
    rows, evidence_list = sql_executor.execute_with_evidence(
        "log.inspect",
        {"task_id": state.task_id, "item_code": item_code},
        evidence_prefix="item-log",
        description=f"物料 {item_code} 相关业务日志",
    )

    if not rows:
        return _make_result(
            "inspect_item_logs",
            status="no_data",
            observation=f"未找到物料 {item_code} 相关的业务日志。",
        )

    log_texts = [str(r.get("log", ""))[:100] for r in rows[:3]]
    observation = f"物料 {item_code} 相关日志（{len(rows)} 条）：{'；'.join(log_texts)}。"
    resource_entities: list[EntityRef] = []
    for row in rows:
        for entity in _extract_resource_entities_from_text(str(row.get("log") or "")):
            _append_unique_entity(resource_entities, entity)

    return _make_result(
        "inspect_item_logs",
        observation=observation,
        new_entities=resource_entities,
        evidence=evidence_list,
        recommended_focus=resource_entities[:5],
        recommended_followups=["inspect_machine_production_sequence", "inspect_machine_load", "inspect_machine_tool_switches", "inspect_tool_usage"],
        decision_hints=_resource_decision_hints(
            "Business logs mention machine/tool entities. Treat them as candidate focus entities and verify them with machine/tool actions."
        ) if resource_entities else [],
    )


# ── 注册 ──

register("inspect_item_inventory", inspect_item_inventory)
register("inspect_item_bom_materials", inspect_item_bom_materials)
register("calculate_bom_material_requirements", calculate_bom_material_requirements)
register("calculate_bom_material_shortage", calculate_bom_material_shortage)
register("inspect_item_substitutions", inspect_item_substitutions)
register("inspect_task_substitution_for_item", inspect_task_substitution_for_item)
register("inspect_item_production", inspect_item_production)
register("inspect_item_resources", inspect_item_resources)
register("inspect_item_logs", inspect_item_logs)

