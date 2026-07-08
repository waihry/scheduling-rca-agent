"""Tool 实体 actions。"""

from __future__ import annotations

from typing import Any

from .action_registry import register
from ..ontology.action_schemas import EntityRef
from ..ontology.core_entities import EntityType
from ..graph.evidence_projection import entity_ref, evidence_ref
from .task_actions import _make_result


def inspect_tool_usage(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    sql_executor = arguments.get("_sql_executor")
    tool_code = current_entity.key.get("tool_code", "")
    rows, evidence_list = sql_executor.execute_with_evidence(
        "tool.get_usage",
        {"task_id": state.task_id, "tool_code": tool_code},
        evidence_prefix="tool-usage",
        description=f"工装 {tool_code} 使用情况",
    )

    if not rows:
        return _make_result(
            "inspect_tool_usage",
            status="no_data",
            observation=f"工装 {tool_code} 在当前 Task 中没有使用记录。",
        )

    row = rows[0]
    machines_used = row.get("machines_used", 0)
    items_produced = row.get("items_produced", 0)
    total = float(row.get("total_amount", 0))
    current_entity.summary.update({
        "machines_used": machines_used,
        "items_produced": items_produced,
        "total_amount": total,
    })

    machine_entities = [
        entity_ref(EntityType.MACHINE, m.strip())
        for m in str(row.get("machines_used_raw", "")).split(",") if m.strip()
    ]

    observation = f"工装 {tool_code}：使用于 {machines_used} 台机器，生产 {items_produced} 种物料，总产出={total}。"

    return _make_result(
        "inspect_tool_usage",
        observation=observation,
        evidence=evidence_list,
        new_entities=machine_entities[:3],
        recommended_focus=machine_entities[:3],
        recommended_followups=["inspect_tool_availability"],
        decision_hints=[{
            "hint_type": "branch_signal",
            "branch": "tool_constraint",
            "signal": "tool_usage_found",
            "reason": "Tool usage was found in the current task; inspect availability/capacity before synthesizing tool conclusions.",
        }],
    )


def inspect_tool_availability(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    sql_executor = arguments.get("_sql_executor")
    tool_code = current_entity.key.get("tool_code", "")
    rows, evidence_list = sql_executor.execute_with_evidence(
        "tool.get_availability",
        {"task_id": state.task_id, "tool_code": tool_code},
        evidence_prefix="tool-availability",
        description=f"工装 {tool_code} 可用性",
    )

    if not rows:
        return _make_result(
            "inspect_tool_availability",
            status="no_data",
            observation=f"工装 {tool_code} 没有可用性数据。",
        )

    row = rows[0]
    capacity = float(row.get("capacity", 0))
    total = float(row.get("total_amount", 0))
    current_entity.summary["capacity"] = capacity
    current_entity.summary["total_amount"] = total

    ratio = total / capacity if capacity > 0 else 0
    observation = f"工装 {tool_code}：容量={capacity}，使用量={total}，使用率={ratio:.1%}。"

    anomaly_labels = []
    if ratio > 0.85:
        anomaly_labels.append({"anomaly_type": "ToolCapacityConstraint", "severity": ratio})

    return _make_result(
        "inspect_tool_availability",
        observation=observation,
        evidence=evidence_list,
        anomaly_labels=anomaly_labels,
        decision_hints=[{
            "hint_type": "branch_signal",
            "branch": "tool_constraint",
            "signal": "tool_capacity_constraint" if ratio > 0.85 else "tool_availability_checked",
            "reason": "Tool availability is direct evidence for or against a tool capacity constraint.",
        }],
    )


# ── 注册 ──

register("inspect_tool_usage", inspect_tool_usage)
register("inspect_tool_availability", inspect_tool_availability)
