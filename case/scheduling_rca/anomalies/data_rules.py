"""数据异常规则 — 诊断数据映射和完整性问题。"""

from __future__ import annotations

from typing import Any


def judge_data_missing(table_name: str, row_count: int) -> dict[str, Any] | None:
    """判断关键表数据缺失。"""
    if row_count == 0:
        return {
            "anomaly_type": "DataMissing",
            "severity": 1.0,
            "facts": {"table_name": table_name, "row_count": row_count},
        }
    return None


def judge_cost_mapping_mismatch(
    sqlite_total: float,
    graph_total: float,
    tolerance: float = 0.01,
) -> dict[str, Any] | None:
    """判断 SQLite 与图谱成本不一致。"""
    if abs(sqlite_total - graph_total) > tolerance:
        return {
            "anomaly_type": "CostMappingMismatch",
            "severity": abs(sqlite_total - graph_total),
            "facts": {
                "sqlite_total": sqlite_total,
                "graph_total": graph_total,
                "diff": abs(sqlite_total - graph_total),
            },
        }
    return None


def judge_graph_schema_incomplete(
    expected_types: list[str],
    actual_types: list[str],
) -> list[dict[str, Any]]:
    """判断图谱 Schema 缺少的实体类型。"""
    labels: list[dict[str, Any]] = []
    for expected in expected_types:
        if expected not in actual_types:
            labels.append({
                "anomaly_type": "SchemaIncomplete",
                "severity": 1.0,
                "facts": {"missing_type": expected},
            })
    return labels
