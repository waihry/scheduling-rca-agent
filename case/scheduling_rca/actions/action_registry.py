"""Action 注册中心：将所有 entity action handler 注册到统一字典。

所有 handler 签名：Callable[[RCAState, EntityRef, dict], ActionResult]
"""

from __future__ import annotations

from typing import Any, Callable

from ..ontology.action_schemas import ActionResult
from ..state.rca_state import RCAState, EntityRef

# handler 签名： (state, current_entity, arguments) -> ActionResult
ActionHandler = Callable[[RCAState, EntityRef, dict[str, Any]], ActionResult]

_registry: dict[str, ActionHandler] = {}


def register(action_name: str, handler: ActionHandler) -> None:
    """注册一个 action handler。"""
    _registry[action_name] = handler


def get_handler(action_name: str) -> ActionHandler | None:
    """获取 action handler。"""
    return _registry.get(action_name)


def list_registered() -> list[str]:
    """列出所有已注册的 action。"""
    return list(_registry.keys())


def import_and_register_all() -> None:
    """从各个 action 模块导入并注册所有 handler。

    在应用启动时调用一次。
    """
    from . import task_actions as _task    # noqa: F401
    from . import order_actions as _order   # noqa: F401
    from . import item_actions as _item     # noqa: F401
    from . import machine_actions as _machine  # noqa: F401
    from . import tool_actions as _tool     # noqa: F401
    from . import log_actions as _log       # noqa: F401
    from . import diagnostic_actions as _diag  # noqa: F401
