"""本体服务：提供 entity → action 的查询和校验能力。"""

from __future__ import annotations

from .action_schemas import ActionSpec
from .core_entities import EntityType
from .entity_actions import ACTION_META, ENTITY_ACTIONS


def get_actions_for_entity(entity_type: str) -> list[ActionSpec]:
    """返回指定实体类型可用的所有 action 规格。"""
    action_names = ENTITY_ACTIONS.get(entity_type, [])
    specs: list[ActionSpec] = []
    for name in action_names:
        meta = ACTION_META.get(name, {})
        specs.append(
            ActionSpec(
                name=name,
                label=meta.get("label", name),
                description=meta.get("description", ""),
                entity_type=entity_type,
                returns=meta.get("returns", []),
                next_entity_types=meta.get("next_entity_types", []),
                risk_level=meta.get("risk_level", "safe"),
            )
        )
    return specs


def is_action_allowed(entity_type: str, action_name: str) -> bool:
    """校验 action 是否属于当前实体类型。"""
    allowed = ENTITY_ACTIONS.get(entity_type, [])
    return action_name in allowed


def get_action_spec(action_name: str) -> ActionSpec | None:
    """根据 action 名称获取规格。"""
    meta = ACTION_META.get(action_name)
    if not meta:
        return None
    return ActionSpec(
        name=action_name,
        label=meta.get("label", action_name),
        description=meta.get("description", ""),
        entity_type=meta.get("entity_type", ""),
        returns=meta.get("returns", []),
        next_entity_types=meta.get("next_entity_types", []),
        risk_level=meta.get("risk_level", "safe"),
    )


def resolve_entity_type_from_id(entity_id: str) -> str | None:
    """从实体 ID 推断实体类型。"""
    prefix = entity_id.split(":", 1)[0]
    mapping = {
        "task": EntityType.TASK,
        "order": EntityType.ORDER,
        "item": EntityType.ITEM,
        "machine": EntityType.MACHINE,
        "tool": EntityType.TOOL,
        "business-log": EntityType.BUSINESS_LOG,
    }
    return mapping.get(prefix)
