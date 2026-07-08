"""Machine 实体 actions。"""

from __future__ import annotations

from typing import Any

from .action_registry import register
from ..ontology.action_schemas import EntityRef, EvidenceRef
from ..ontology.core_entities import EntityType
from ..graph.evidence_projection import entity_ref, evidence_ref
from .task_actions import _make_result


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _tool_codes_from_value(value: Any) -> list[str]:
    result: list[str] = []
    if value in (None, ""):
        return result
    values = value if isinstance(value, list) else [value]
    for raw in values:
        for part in str(raw).split(","):
            code = part.strip()
            if code and code not in result:
                result.append(code)
    return result


def _tool_entities_from_values(values: list[Any]) -> list[EntityRef]:
    entities: list[EntityRef] = []
    seen: set[str] = set()
    for value in values:
        for code in _tool_codes_from_value(value):
            if code in seen:
                continue
            entities.append(entity_ref(EntityType.TOOL, code, summary={"candidate_reason": "used in machine production sequence"}))
            seen.add(code)
    return entities


def inspect_machine_production_sequence(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    machine_code = current_entity.key.get("machine_code")
    rows = executor.inspect_machine_production_sequence(state.graph_id, current_entity.id, state.task_id)

    if not rows:
        return _make_result(
            "inspect_machine_production_sequence",
            status="no_data",
            observation=f"Machine {machine_code} has no production records in the current Task.",
            missing_evidence=["PRODUCES_ITEM"],
        )

    item_entities: dict[str, EntityRef] = {}
    evidence_list: list[EvidenceRef] = []
    tool_values: list[Any] = []
    for row in rows:
        item_code = row.get("item_code")
        tool_values.append(row.get("tool_code"))
        if item_code and item_code not in item_entities:
            item_entities[item_code] = entity_ref(
                EntityType.ITEM,
                item_code,
                summary={"produced_quantity": float(row.get("produced_quantity", 0))},
            )
        evidence_list.append(evidence_ref(
            "edge",
            f"Machine {machine_code} produced {item_code}: quantity={row.get('produced_quantity')}, day={row.get('production_day')}",
            evidence_id=f"evidence:prod-seq:{state.task_id}:{machine_code}:{row.get('production_day')}",
            source="PRODUCES_ITEM",
            facts=dict(row),
        ))

    tool_entities = _tool_entities_from_values(tool_values)
    items_str = ", ".join(item_entities.keys())
    tools_str = ", ".join(entity.key.get("tool_code", "") for entity in tool_entities)
    observation = f"Machine {machine_code} production sequence: {len(rows)} rows; items={items_str}; tools={tools_str or 'none'}."

    return _make_result(
        "inspect_machine_production_sequence",
        observation=observation,
        new_entities=list(item_entities.values()) + tool_entities,
        evidence=evidence_list,
        recommended_focus=(tool_entities[:3] + list(item_entities.values())[:3])[:5],
        recommended_followups=["inspect_machine_load", "inspect_machine_calendar", "inspect_machine_item_switches", "inspect_machine_tool_switches", "inspect_tool_usage"],
        decision_hints=[{
            "hint_type": "candidate_next_branch",
            "branches": ["machine_constraint", "tool_constraint", "process_or_setup_constraint"],
            "candidate_entities": [entity.id for entity in tool_entities[:3]],
            "reason": "Machine production sequence includes tool usage; inspect load/switching and jump to tools when tool constraints are plausible.",
        }],
    )

def inspect_machine_load(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    row = executor.inspect_machine_load(state.graph_id, current_entity.id, state.task_id)

    if not row:
        return _make_result(
            "inspect_machine_load",
            status="no_data",
            observation=f"机器 {current_entity.key.get('machine_code')} 没有负载数据。",
        )

    capacity = _safe_float(row.get("capacity"))
    total_prod = _safe_float(row.get("total_produced"))
    load_ratio = _safe_float(row.get("load_ratio"))

    current_entity.summary.update({
        "capacity": capacity,
        "total_produced": total_prod,
        "load_ratio": load_ratio,
    })

    ev = evidence_ref(
        "summary",
        f"机器 {current_entity.key.get('machine_code')}：容量={capacity}，产出={total_prod}，负载率={load_ratio:.1%}",
        evidence_id=f"evidence:machine-load:{state.task_id}:{current_entity.key.get('machine_code')}",
        source="Machine + PRODUCES_ITEM",
        entity_ids=[current_entity.id],
        facts={"capacity": capacity, "total_produced": total_prod, "load_ratio": load_ratio},
    )

    anomaly_labels = []
    if load_ratio > 0.85:
        anomaly_labels.append({"anomaly_type": "HighMachineLoad", "severity": load_ratio})

    observation = f"机器 {current_entity.key.get('machine_code')} 负载率={load_ratio:.1%}（容量={capacity}, 产出={total_prod}）。"

    return _make_result(
        "inspect_machine_load",
        observation=observation,
        evidence=[ev],
        anomaly_labels=anomaly_labels,
        decision_hints=[{
            "hint_type": "branch_signal",
            "branch": "machine_constraint",
            "signal": "high_load" if load_ratio > 0.85 else "load_checked",
            "reason": "Machine load is direct evidence for or against a machine capacity constraint.",
        }],
    )


def inspect_machine_calendar(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    sql_executor = arguments.get("_sql_executor")
    machine_code = current_entity.key.get("machine_code", "")
    rows, evidence_list = sql_executor.execute_with_evidence(
        "machine.get_calendar",
        {"task_id": state.task_id, "machine_code": machine_code},
        evidence_prefix="machine-calendar",
        description=f"机器 {machine_code} 生产日历",
    )

    if not rows:
        return _make_result(
            "inspect_machine_calendar",
            status="no_data",
            observation=f"机器 {machine_code} 没有生产日历数据。",
        )

    row = rows[0]
    first = row.get("first_production_day", "")
    last = row.get("last_production_day", "")
    active = row.get("active_days", 0)
    observation = f"机器 {machine_code}：首个生产日={first}，最后生产日={last}，活跃天数={active}。"

    return _make_result(
        "inspect_machine_calendar",
        observation=observation,
        evidence=evidence_list,
    )


def inspect_machine_item_switches(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    row = executor.inspect_machine_item_switches(state.graph_id, current_entity.id, state.task_id)

    if not row:
        return _make_result(
            "inspect_machine_item_switches",
            status="no_data",
            observation=f"机器 {current_entity.key.get('machine_code')} 没有物料切换数据。",
        )

    swap_count = int(row.get("item_swap_count", 0))
    current_entity.summary["item_swap_count"] = swap_count

    anomaly_labels = []
    if swap_count > 10:
        anomaly_labels.append({"anomaly_type": "FrequentItemSwitch", "severity": swap_count})

    observation = f"机器 {current_entity.key.get('machine_code')} 物料切换次数={swap_count}。"

    return _make_result(
        "inspect_machine_item_switches",
        observation=observation,
        anomaly_labels=anomaly_labels,
        recommended_followups=["inspect_machine_tool_switches"],
        decision_hints=[{
            "hint_type": "branch_signal",
            "branch": "process_or_setup_constraint",
            "signal": "frequent_item_switch" if swap_count > 10 else "item_switch_checked",
            "reason": "Item switching can explain lost effective production capacity when frequent.",
        }],
    )


def inspect_machine_tool_switches(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    executor = arguments.get("_executor")
    row = executor.inspect_machine_tool_switches(state.graph_id, current_entity.id, state.task_id)

    if not row:
        return _make_result(
            "inspect_machine_tool_switches",
            status="no_data",
            observation=f"机器 {current_entity.key.get('machine_code')} 没有工装切换数据。",
        )

    swap_count = int(row.get("tool_swap_count", 0))
    current_entity.summary["tool_swap_count"] = swap_count

    anomaly_labels = []
    if swap_count > 5:
        anomaly_labels.append({"anomaly_type": "FrequentToolSwitch", "severity": swap_count})

    tool_entities = _tool_entities_from_values(row.get("tool_sequence") or [])
    recent_text = "\n".join(state.recent_observations or [])
    tool_entities.sort(
        key=lambda entity: 0 if entity.key.get("tool_code") in recent_text else 1
    )
    tool_text = ", ".join(entity.key.get("tool_code", "") for entity in tool_entities)
    observation = f"机器 {current_entity.key.get('machine_code')} 工装切换次数={swap_count}，涉及工装={tool_text or 'none'}。"

    return _make_result(
        "inspect_machine_tool_switches",
        observation=observation,
        new_entities=tool_entities,
        anomaly_labels=anomaly_labels,
        recommended_focus=tool_entities[:5],
        recommended_followups=["inspect_tool_usage", "inspect_tool_availability"],
        decision_hints=[{
            "hint_type": "candidate_next_branch",
            "branches": ["tool_constraint"],
            "candidate_entities": [entity.id for entity in tool_entities[:5]],
            "reason": "Tool switching was observed on the current machine; verify usage and availability on the involved tools.",
        }] if tool_entities else [],
    )


# ── 注册 ──

register("inspect_machine_production_sequence", inspect_machine_production_sequence)
register("inspect_machine_load", inspect_machine_load)
register("inspect_machine_calendar", inspect_machine_calendar)
register("inspect_machine_item_switches", inspect_machine_item_switches)
register("inspect_machine_tool_switches", inspect_machine_tool_switches)

