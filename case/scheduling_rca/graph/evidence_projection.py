"""将 Neo4j 查询结果转换为统一的 EntityRef / EdgeRef / EvidenceRef。

所有 graph query 函数调用这些投影函数，确保输出格式一致。
"""

from __future__ import annotations

import hashlib
from typing import Any

from ..ontology.action_schemas import EdgeRef, EntityRef, EvidenceRef
from ..ontology.core_entities import EntityType
from ..ontology.core_relations import RelationType


def _short_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def entity_ref(
    entity_type: str,
    key_value: str,
    *,
    label: str | None = None,
    summary: dict[str, Any] | None = None,
    visual: dict[str, Any] | None = None,
    extra_key: dict[str, Any] | None = None,
) -> EntityRef:
    """创建标准 EntityRef。

    Args:
        entity_type: Task / Order / Item / Machine / Tool / BusinessLog
        key_value: 实体标识值（task_id, order_code, item_code 等）
    """
    id_map = {
        EntityType.TASK: f"task:{key_value}",
        EntityType.ORDER: f"order:{key_value}",
        EntityType.ITEM: f"item:{key_value}",
        EntityType.MACHINE: f"machine:{key_value}",
        EntityType.TOOL: f"tool:{key_value}",
        EntityType.BUSINESS_LOG: f"business-log:{key_value}",
    }
    entity_id = id_map.get(entity_type, f"{entity_type.lower()}:{key_value}")

    key = extra_key or {}
    if entity_type == EntityType.TASK:
        key.setdefault("task_id", int(key_value) if key_value.isdigit() else key_value)
    elif entity_type == EntityType.ORDER:
        key.setdefault("order_code", key_value)
    elif entity_type == EntityType.ITEM:
        key.setdefault("item_code", key_value)
    elif entity_type == EntityType.MACHINE:
        key.setdefault("machine_code", key_value)
    elif entity_type == EntityType.TOOL:
        key.setdefault("tool_code", key_value)

    return EntityRef(
        id=entity_id,
        type=entity_type,
        label=label or f"{entity_type} {key_value}",
        key=key,
        summary=summary or {},
        visual=visual or {
            "group": entity_type,
            "status": "visited",
            "severity": "normal",
            "display_label": label or str(key_value),
        },
    )


def edge_ref(
    source_id: str,
    relation: str,
    target_id: str,
    *,
    edge_id: str | None = None,
    properties: dict[str, Any] | None = None,
    source_table: str | None = None,
    source_row_id: str | None = None,
    action_name: str | None = None,
    visual: dict[str, Any] | None = None,
) -> EdgeRef:
    """创建标准 EdgeRef。"""
    props = dict(properties or {})
    return EdgeRef(
        id=edge_id or f"{source_id}|{relation}|{target_id}",
        source=source_id,
        relation=relation,
        target=target_id,
        properties=props,
        source_table=source_table or props.get("source_table"),
        source_row_id=source_row_id or props.get("source_row_id"),
        action_name=action_name,
        visual=visual or {"status": "visited", "severity": "normal", "label": relation},
    )


def evidence_ref(
    evidence_type: str,
    description: str,
    *,
    evidence_id: str | None = None,
    source: str | None = None,
    source_table: str | None = None,
    source_row_id: str | None = None,
    entity_ids: list[str] | None = None,
    edge_ids: list[str] | None = None,
    facts: dict[str, Any] | None = None,
    confidence: float | None = None,
) -> EvidenceRef:
    """创建标准 EvidenceRef。"""
    eid = evidence_id or f"evidence:{source or 'unknown'}:{_short_hash(description)}"
    return EvidenceRef(
        id=eid,
        evidence_type=evidence_type,  # type: ignore[arg-type]
        description=description,
        source=source,
        source_table=source_table,
        source_row_id=source_row_id,
        entity_ids=entity_ids or [],
        edge_ids=edge_ids or [],
        facts=facts or {},
        confidence=confidence,
    )


def properties_to_dict(props: Any) -> dict[str, Any]:
    """安全地将 Neo4j 属性转为 dict。"""
    if props is None:
        return {}
    if isinstance(props, dict):
        return props
    return dict(props) if hasattr(props, "items") else {}
