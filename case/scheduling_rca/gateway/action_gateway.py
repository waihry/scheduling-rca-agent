"""Action Gateway：统一的 action 调度入口。

负责：
1. action 权限校验
2. handler 调用
3. state 更新
4. frontier 更新
5. context 构造
"""

from __future__ import annotations

import json
from typing import Any

from ..actions.action_registry import get_handler
from ..ontology.action_schemas import ActionResult
from ..ontology.ontology_service import is_action_allowed
from ..state.rca_state import RCAState
from ..state import state_store
from ..state import frontier as frontier_mgr
from .context_builder import build_action_observation


class ActionGateway:
    """Action 调度网关。"""

    def __init__(self) -> None:
        pass

    @staticmethod
    def _action_key(entity_id: str | None, action_name: str, arguments: dict[str, Any]) -> str:
        public_args = {key: value for key, value in arguments.items() if not key.startswith("_")}
        return json.dumps(
            {"entity_id": entity_id, "action_name": action_name, "arguments": public_args},
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )

    def execute(
        self,
        session_id: str,
        action_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        graph_executor: Any = None,
        sql_executor: Any = None,
    ) -> tuple[dict[str, Any], ActionResult]:
        """执行一个 entity action。

        Args:
            session_id: RCA 会话 ID
            action_name: 要执行的 action 名称
            arguments: action 参数
            graph_executor: GraphQueryExecutor 实例
            sql_executor: SqlExecutor 实例

        Returns:
            (context_dict, ActionResult)
        """
        state = state_store.load_session(session_id)
        args = dict(arguments or {})

        if graph_executor:
            args["_executor"] = graph_executor
        if sql_executor:
            args["_sql_executor"] = sql_executor

        entity_type = state.current_entity.type if state.current_entity else "Unknown"
        action_key = self._action_key(state.current_entity.id if state.current_entity else None, action_name, args)

        # ══ 权限校验 ══
        if not is_action_allowed(entity_type, action_name):
            result = ActionResult(
                action_name=action_name,
                status="rejected",
                observation=f"Action '{action_name}' 不允许在实体类型 '{entity_type}' 上执行。",
            )
            return build_action_observation(state, result), result

        # ══ 获取 handler ══
        if action_key in state.executed_action_keys:
            if state.last_repeat_action_key == action_key:
                state.repeat_block_count += 1
            else:
                state.repeat_block_count = 1
                state.last_repeat_action_key = action_key
            result = ActionResult(
                action_name=action_name,
                status="rejected",
                observation=f"Action '{action_name}' has already been executed on the current entity with the same arguments.",
            )
            state = state_store.apply_action_result(state, result)
            state_store.save_session(state)
            context = build_action_observation(state, result)
            context["repeat_blocked"] = True
            context["must_not_retry_same_action"] = True
            context["repeat_block_count"] = state.repeat_block_count
            context["hint"] = (
                "This action was already executed on the current entity. "
                "Choose a preferred action from action_guidance, jump to a relevant entity, or backtrack to a sibling cause branch."
            )
            if state.repeat_block_count >= 2:
                context["force_turn"] = "backtrack_or_jump"
            return context, result

        handler = get_handler(action_name)
        if handler is None:
            result = ActionResult(
                action_name=action_name,
                status="error",
                observation=f"未找到 action handler: {action_name}",
            )
            return build_action_observation(state, result), result

        # ══ 执行 handler ══
        try:
            result = handler(state, state.current_entity, args)
        except Exception as exc:
            result = ActionResult(
                action_name=action_name,
                status="error",
                observation=f"执行 {action_name} 时发生错误：{exc}",
            )

        # ══ 更新 frontier ══
        # Frontier must be updated before new entities are merged into visited_entities.
        # Otherwise newly discovered entities are treated as already visited and never
        # become candidates for jump/backtrack navigation.
        frontier_mgr.update_frontier(state, result)

        # ══ 更新 state ══
        state = state_store.apply_action_result(state, result)
        if result.status == "ok":
            state.executed_action_keys.add(action_key)
            state.repeat_block_count = 0
            state.last_repeat_action_key = None

        # ══ 保存 state ══
        state_store.save_session(state)

        # ══ 构建返回的 context ══
        context = build_action_observation(state, result)

        return context, result


# 全局单例
gateway = ActionGateway()
