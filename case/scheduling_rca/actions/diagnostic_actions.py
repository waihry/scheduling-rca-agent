"""Diagnostic actions — 数据诊断和映射检查。

这些 action 的 risk_level 为 "diagnostic" 或 "expensive"，
只在正常 RCA 路径走不通时使用。
"""

from __future__ import annotations

from typing import Any

from .action_registry import register
from ..ontology.action_schemas import EvidenceRef, EntityRef
from ..graph.evidence_projection import evidence_ref
from .task_actions import _make_result


def diagnose_task_data_presence(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    """检查 SQLite 中当前 task 在各关键表的数据存在性。"""
    sql_executor = arguments.get("_sql_executor")
    rows, evidence_list = sql_executor.execute_with_evidence(
        "task.check_data_presence",
        {"task_id": state.task_id},
        evidence_prefix="data-presence",
        description=f"Task {state.task_id} 数据存在性诊断",
    )

    if not rows:
        return _make_result(
            "diagnose_task_data_presence",
            status="error",
            observation="无法执行数据存在性诊断。",
        )

    row = rows[0]
    facts = {
        "algorithm_task": row.get("algorithm_task_rows", 0),
        "biz_cost_result": row.get("cost_result_rows", 0),
        "biz_order_delivery_result": row.get("delivery_rows", 0),
        "biz_machine_production_result": row.get("production_rows", 0),
        "biz_item_substitution_result": row.get("substitution_rows", 0),
        "business_log": row.get("log_rows", 0),
    }

    missing_tables = [k for k, v in facts.items() if isinstance(v, (int, float)) and v == 0]
    status = "inconsistent" if missing_tables else "ok"
    observation = f"数据存在性：{', '.join(f'{k}={v}' for k, v in facts.items())}。"

    return _make_result(
        "diagnose_task_data_presence",
        status=status,
        observation=observation,
        evidence=evidence_list,
        missing_evidence=missing_tables,
        recommended_followups=["diagnose_cost_mapping"] if missing_tables else [],
    )


def diagnose_cost_mapping(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    """对比 SQLite biz_cost_result 与 Neo4j Task 节点的成本字段。"""
    sql_executor = arguments.get("_sql_executor")
    executor = arguments.get("_executor")

    # SQLite 中的成本
    sql_rows, _ = sql_executor.execute_with_evidence(
        "profile_task_costs", {},
        evidence_prefix="cost-mapping",
        description="Task 成本映射诊断",
    )
    sql_cost = None
    for row in sql_rows:
        if int(row.get("task_id", 0)) == state.task_id:
            sql_cost = row
            break

    # Neo4j 中的成本
    profile = executor.get_task_cost_profile(state.graph_id, state.task_id)

    sql_exists = sql_cost is not None
    graph_exists = profile is not None

    facts = {
        "sqlite_cost_exists": sql_exists,
        "graph_task_exists": graph_exists,
    }
    missing = []
    if not sql_exists:
        missing.append("biz_cost_result")
    if not graph_exists:
        missing.append("Task(GraphNode)")

    if missing:
        observation = f"成本映射存在缺失：{', '.join(missing)}。"
        status = "inconsistent"
    else:
        sql_total = float(sql_cost.get("total_cost", 0))
        graph_total = float(profile["effective_costs"].get("total_cost", 0))
        observation = f"SQLite total_cost={sql_total}, Neo4j total_cost={graph_total}。" + (
            " 一致。" if abs(sql_total - graph_total) < 0.01 else " 存在差异，需检查成本注入逻辑。"
        )
        status = "ok" if abs(sql_total - graph_total) < 0.01 else "inconsistent"

    ev = evidence_ref(
        "summary",
        observation,
        evidence_id=f"evidence:cost-mapping:{state.task_id}",
        source="SQLite + Neo4j",
        facts=facts,
    )

    return _make_result(
        "diagnose_cost_mapping",
        status=status,
        observation=observation,
        evidence=[ev],
        missing_evidence=missing,
    )


def diagnose_graph_schema(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    """读取图谱 Schema 摘要，诊断图谱是否完整。"""
    executor = arguments.get("_executor")
    schema = executor.read_graph_schema_summary(state.graph_id)

    node_types = schema.get("node_types", {})
    relation_types = schema.get("relation_types", {})
    total_nodes = sum(node_types.values())
    total_relations = sum(relation_types.values())

    observation = f"图谱 Schema：{total_nodes} 节点（{', '.join(f'{k}={v}' for k, v in sorted(node_types.items()))}）、{total_relations} 关系（{', '.join(f'{k}={v}' for k, v in sorted(relation_types.items()))}）。"

    ev = evidence_ref(
        "summary",
        observation,
        evidence_id=f"evidence:schema:{state.graph_id}",
        source="Neo4j",
        facts={"node_types": node_types, "relation_types": relation_types},
    )

    missing = []
    expected_types = ["Task", "Order", "Item", "Machine", "Tool", "BusinessLog"]
    for t in expected_types:
        if t not in node_types:
            missing.append(t)

    return _make_result(
        "diagnose_graph_schema",
        status="inconsistent" if missing else "ok",
        observation=observation,
        evidence=[ev],
        missing_evidence=missing,
    )


def inspect_raw_sqlite_records(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    """诊断：直接查询原始表的前 N 行。仅用于数据诊断。"""
    table_name = arguments.get("table_name", "biz_cost_result")
    limit_count = arguments.get("limit_count", 5)
    sql_executor = arguments.get("_sql_executor")

    if not sql_executor:
        return _make_result(
            "inspect_raw_sqlite_records",
            status="error",
            observation="SQL 执行器不可用。",
        )

    try:
        rows = sql_executor.execute_binding("diagnostic.raw_table_rows", {
            "table_name": table_name, "limit_count": limit_count,
        })
    except Exception as exc:
        return _make_result(
            "inspect_raw_sqlite_records",
            status="error",
            observation=f"查询表 {table_name} 失败：{exc}",
        )

    columns = list(rows[0].keys()) if rows else []
    observation = f"表 {table_name}：{len(rows)} 行，列={columns}。"

    evidence_list = [
        evidence_ref(
            "sql_row",
            f"{table_name} row {i}",
            evidence_id=f"evidence:raw:{table_name}:{i}",
            source=f"sqlite:{table_name}",
            facts=dict(row),
        )
        for i, row in enumerate(rows[:3])
    ]

    return _make_result(
        "inspect_raw_sqlite_records",
        observation=observation,
        evidence=evidence_list,
    )


# ── 注册 ──

register("diagnose_task_data_presence", diagnose_task_data_presence)
register("diagnose_cost_mapping", diagnose_cost_mapping)
register("diagnose_graph_schema", diagnose_graph_schema)
register("inspect_raw_sqlite_records", inspect_raw_sqlite_records)
