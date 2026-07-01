"""图谱 Schema 摘要工具。"""

from __future__ import annotations

from typing import Any


def format_schema_summary(node_types: dict[str, int], relation_types: dict[str, int]) -> dict[str, Any]:
    """格式化图谱 Schema 摘要。"""
    return {
        "node_types": node_types,
        "relation_types": relation_types,
        "total_nodes": sum(node_types.values()),
        "total_relations": sum(relation_types.values()),
    }


def describe_schema(node_types: dict[str, int], relation_types: dict[str, int]) -> str:
    """生成 Schema 摘要的文字描述。"""
    node_desc = ", ".join(f"{k}={v}" for k, v in sorted(node_types.items()))
    rel_desc = ", ".join(f"{k}={v}" for k, v in sorted(relation_types.items()))
    return f"实体类型：{node_desc or '无'}；关系类型：{rel_desc or '无'}。"
