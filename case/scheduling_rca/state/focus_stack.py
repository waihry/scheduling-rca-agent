"""焦点栈管理：维护推理路径，支持 push / pop / backtrack。"""

from __future__ import annotations

from ..ontology.action_schemas import EntityRef
from .rca_state import RCAState


def push_focus(state: RCAState, entity: EntityRef) -> None:
    """将当前焦点压栈，设置新焦点。"""
    if state.current_entity is not None:
        state.focus_stack.append(state.current_entity)
    state.current_entity = entity


def pop_focus(state: RCAState) -> EntityRef | None:
    """弹出栈顶，回退到上一个焦点。"""
    if state.focus_stack:
        state.current_entity = state.focus_stack.pop()
        return state.current_entity
    return None


def peek_parent(state: RCAState) -> EntityRef | None:
    """查看当前焦点的父实体（不出栈）。"""
    if state.focus_stack:
        return state.focus_stack[-1]
    return None


def back_to_root(state: RCAState) -> EntityRef | None:
    """回退到推理链的根实体（task root）。"""
    if not state.focus_stack:
        return state.current_entity
    root = state.focus_stack[0]
    state.current_entity = root
    state.focus_stack = []
    return root


def get_focus_depth(state: RCAState) -> int:
    """当前推理深度。"""
    return len(state.focus_stack)


def get_focus_chain(state: RCAState) -> list[str]:
    """获取从根到当前的实体 ID 链。"""
    return [e.id for e in state.focus_stack] + ([state.current_entity.id] if state.current_entity else [])
