"""Context 元工具：get_current_context。"""

from __future__ import annotations

import json

from ..state.state_store import SESSION_STORE
from ..gateway.context_builder import build_current_context


def handle_get_current_context(input_data: dict) -> str:
    """返回当前实体摘要、已知事实、最近 observation、frontier 和可用 action。

    规则：
    - 不能返回全图
    - 只返回当前实体上下文、最近少量 observation、Top-N frontier
    - 长列表分页、长日志截断
    """
    session_id = input_data.get("session_id", "")
    if session_id not in SESSION_STORE:
        return json.dumps({"error": f"unknown session: {session_id}"})

    state = SESSION_STORE[session_id]
    context = build_current_context(state)
    return json.dumps(context, ensure_ascii=False)
