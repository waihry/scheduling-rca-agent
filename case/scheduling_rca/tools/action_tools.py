"""Action 元工具：execute_entity_action。"""

from __future__ import annotations

import json

from ..gateway.action_gateway import gateway


def handle_execute_entity_action(input_data: dict, *, graph_executor=None, sql_executor=None) -> str:
    """执行当前实体允许的一个 action。

    权限规则：只能执行 current_entity.type 对应的 ENTITY_ACTIONS 中存在的 action。
    如果 action 不在 available_actions 中，返回 rejected。
    """
    session_id = input_data.get("session_id", "")
    action_name = input_data.get("action_name", "")
    arguments = input_data.get("arguments", {})

    context, result = gateway.execute(
        session_id,
        action_name,
        arguments,
        graph_executor=graph_executor,
        sql_executor=sql_executor,
    )

    return json.dumps({
        "action_name": result.action_name,
        "status": result.status,
        "observation": result.observation,
        "discovered_entities": [
            {"id": e.id, "type": e.type, "summary": e.summary}
            for e in result.new_entities[:10]
        ],
        "anomaly_signals": result.anomaly_labels,
        "evidence_count": len(result.evidence),
        "missing_evidence": result.missing_evidence,
        "suggested_next_actions": result.recommended_followups[:5],
        "working_hypotheses": result.possible_hypotheses,
    }, ensure_ascii=False)
