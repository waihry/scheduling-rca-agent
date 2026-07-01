"""BusinessLog 实体 actions。"""

from __future__ import annotations

from typing import Any

from .action_registry import register
from ..ontology.action_schemas import EntityRef, EvidenceRef
from ..ontology.core_entities import EntityType
from ..graph.evidence_projection import entity_ref, evidence_ref
from .task_actions import _make_result


def inspect_log_detail(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    log_id = current_entity.key.get("log_id") or current_entity.id.split(":", 1)[-1]
    sql_executor = arguments.get("_sql_executor")
    rows, evidence_list = sql_executor.execute_with_evidence(
        "log.inspect",
        {"task_id": state.task_id, "item_code": None},
        evidence_prefix="log-detail",
        description=f"日志 {log_id} 详情",
    )

    matched = [r for r in rows if str(r.get("id", "")) == log_id] if rows else []
    if not matched:
        return _make_result(
            "inspect_log_detail",
            status="no_data",
            observation=f"未找到日志 {log_id}。",
        )

    row = matched[0]
    log_text = str(row.get("log", ""))
    current_entity.summary.update({
        "log_type": row.get("type"),
        "log_text": log_text[:500],
    })

    observation = f"日志 {log_id}：类型={row.get('type')}，文本={log_text[:200]}。"

    return _make_result(
        "inspect_log_detail",
        observation=observation,
        evidence=evidence_list[:1],
        recommended_followups=["jump_to_mentioned_entities"],
    )


def jump_to_mentioned_entities(state: "RCAState", current_entity: EntityRef, arguments: dict[str, Any]) -> ActionResult:
    """从 BusinessLog 的文本中识别被提及的 Item。"""
    log_text = current_entity.summary.get("log_text", "")
    if not log_text:
        return _make_result(
            "jump_to_mentioned_entities",
            status="no_data",
            observation="当前日志没有文本内容，无法提取提及的实体。",
        )

    # 简单提取 item_ 开头的物料编码
    import re
    item_codes = list(set(re.findall(r'item_\d+', log_text)))

    if not item_codes:
        return _make_result(
            "jump_to_mentioned_entities",
            status="no_data",
            observation="日志文本中未找到 item 编码。",
        )

    item_entities = [
        entity_ref(EntityType.ITEM, code, summary={"mentioned_in_log": current_entity.id})
        for code in item_codes
    ]

    observation = f"日志 {current_entity.id} 提到 {len(item_entities)} 个物料：{', '.join(item_codes[:10])}。"

    return _make_result(
        "jump_to_mentioned_entities",
        observation=observation,
        new_entities=item_entities,
        recommended_focus=item_entities[:3],
    )


# ── 注册 ──

register("inspect_log_detail", inspect_log_detail)
register("jump_to_mentioned_entities", jump_to_mentioned_entities)
