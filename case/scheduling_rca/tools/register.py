"""元工具注册：将所有上层元工具注册为 NekoClaw FunctionTool。

这里不暴露任何细粒度 entity action，agent 只能通过 8 个元工具与 RCA 框架交互。
"""

from __future__ import annotations

from typing import Any

from .session_tools import handle_start_rca_session, handle_diagnose_session_state
from .context_tools import handle_get_current_context
from .action_tools import handle_execute_entity_action
from .navigation_tools import handle_jump_to_entity, handle_backtrack_focus
from .synthesis_tools import handle_get_reasoning_graph, handle_synthesize_current_evidence


def register_tools(
    registry: Any,
    *,
    graph_executor: Any = None,
    sql_executor: Any = None,
) -> list:
    """注册所有元工具到 NekoClaw registry。

    Args:
        registry: NekoClaw tool registry（有 .register(FunctionTool) 方法）
        graph_executor: GraphQueryExecutor 实例
        sql_executor: SqlExecutor 实例

    Returns:
        注册的 FunctionTool 列表
    """
    from nekoclaw.tools import FunctionTool

    tools: list[FunctionTool] = []

    def _register(name: str, description: str, schema: dict, handler) -> None:
        async def _wrap(input_data: dict[str, Any], ctx) -> str:
            return handler(input_data)

        tool = FunctionTool(
            name=name,
            description=description,
            input_schema=schema,
            execute_fn=_wrap,
        )
        registry.register(tool)
        tools.append(tool)

    # ── 1. start_rca_session ──
    _register(
        "start_rca_session",
        "创建一次 RCA 会话。传入用户问题，返回 session_id 和初始实体的可用 action。"
        "这是所有 RCA 分析的入口，必须在调用其他 RCA 工具之前先调用。",
        {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "用户的根因分析问题。例如：'任务 2063858363246186496 是否存在延误成本，原因是什么？'",
                },
                "task_id": {
                    "type": "integer",
                    "description": "排程任务 ID。如果用户问题中提到了具体的 task_id，填入此处。",
                },
                "order_code": {
                    "type": "string",
                    "description": "可选。原始订单号，例如 O_1780628138832。",
                },
                "item_code": {
                    "type": "string",
                    "description": "可选。物料编码，例如 item_393。",
                },
                "machine_code": {
                    "type": "string",
                    "description": "可选。机器编码。",
                },
                "tool_code": {
                    "type": "string",
                    "description": "可选。工装编码。",
                },
            },
            "required": ["question"],
        },
        handle_start_rca_session,
    )

    # ── 2. get_current_context ──
    _register(
        "get_current_context",
        "返回当前推理上下文：当前实体、已知事实、最近 observation、前沿实体、可用 action 列表。"
        "在每个推理步骤开始前调用，了解当前可用的操作。",
        {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "RCA 会话 ID，由 start_rca_session 返回。",
                },
            },
            "required": ["session_id"],
        },
        handle_get_current_context,
    )

    # ── 3. execute_entity_action ──
    _register(
        "execute_entity_action",
        "执行一个实体 action。只能执行 current_entity 对应类型的可用 action。"
        "每次只选择一个 action，根据返回的 observation 决定下一步。"
        "如果 action 不可用，后端会返回 rejected。",
        {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "RCA 会话 ID。",
                },
                "action_name": {
                    "type": "string",
                    "description": "要执行的 action 名称。必须来自 get_current_context 返回的 available_actions。",
                },
                "arguments": {
                    "type": "object",
                    "description": "可选。action 的参数。大部分 action 不需要参数，少数需要 order_codes 或 entity_id。",
                },
            },
            "required": ["session_id", "action_name"],
        },
        lambda input_data: handle_execute_entity_action(
            input_data,
            graph_executor=graph_executor,
            sql_executor=sql_executor,
        ),
    )

    # ── 4. jump_to_entity ──
    _register(
        "jump_to_entity",
        "将当前推理焦点切换到已发现的实体。只能跳转到已访问或前沿实体。"
        "当你发现一个更有价值的实体需要深入调查时使用。",
        {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "RCA 会话 ID。",
                },
                "entity_id": {
                    "type": "string",
                    "description": "目标实体 ID。例如 'order:O_1780628138832' 或 'item:item_393'。",
                },
            },
            "required": ["session_id", "entity_id"],
        },
        handle_jump_to_entity,
    )

    # ── 5. backtrack_focus ──
    _register(
        "backtrack_focus",
        "回退到上一个焦点实体。当当前路径无证据、无可用 action 或假设走不通时使用。"
        "mode='parent' 回退到上一级，mode='root' 回退到根实体，mode='frontier' 切换到下一个候选。",
        {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "RCA 会话 ID。",
                },
                "mode": {
                    "type": "string",
                    "description": "回退模式：'parent'（回退到上一级）、'root'（回退到根）、'frontier'（切换到候选）。",
                    "enum": ["parent", "root", "frontier"],
                },
            },
            "required": ["session_id"],
        },
        handle_backtrack_focus,
    )

    # ── 6. get_reasoning_graph ──
    _register(
        "get_reasoning_graph",
        "获取当前 RCA 推理链路的完整图谱数据：实体节点、关系边、推理步骤和证据。"
        "在需要前端可视化推理链路时调用。",
        {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "RCA 会话 ID。",
                },
            },
            "required": ["session_id"],
        },
        handle_get_reasoning_graph,
    )

    # ── 7. synthesize_current_evidence ──
    _register(
        "synthesize_current_evidence",
        "基于当前 session 已收集的所有 evidence 生成四段式 RCA 结论。"
        "不会查询新数据，不会补充未验证事实。"
        "在证据链完整后调用，输出：问题理解、推理过程、可能根因、处理建议。",
        {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "RCA 会话 ID。",
                },
            },
            "required": ["session_id"],
        },
        handle_synthesize_current_evidence,
    )

    # ── 8. diagnose_session_state ──
    _register(
        "diagnose_session_state",
        "返回当前 session 的详细状态信息，包含所有计数器和最近操作。"
        "用于调试和会话状态检查。",
        {
            "type": "object",
            "properties": {
                "session_id": {
                    "type": "string",
                    "description": "RCA 会话 ID。",
                },
            },
            "required": ["session_id"],
        },
        handle_diagnose_session_state,
    )

    return tools
