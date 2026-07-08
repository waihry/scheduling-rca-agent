"""RCA 会话状态存储。

先用内存 dict 实现，后续可替换为 SQLite / Redis。
"""

from __future__ import annotations

from typing import Any

from ..ontology.action_schemas import ActionResult, ReasoningStep
from .rca_state import RCAState

# ── 全局会话存储 ──

SESSION_STORE: dict[str, RCAState] = {}


def load_session(session_id: str) -> RCAState:
    """加载会话。不存在时抛 KeyError。"""
    if session_id not in SESSION_STORE:
        raise KeyError(f"unknown RCA session: {session_id}")
    return SESSION_STORE[session_id]


def save_session(state: RCAState) -> None:
    """保存会话状态。"""
    SESSION_STORE[state.session_id] = state


def delete_session(session_id: str) -> None:
    """删除会话。"""
    SESSION_STORE.pop(session_id, None)


def session_exists(session_id: str) -> bool:
    return session_id in SESSION_STORE


# ── State 更新规则 ──


def apply_action_result(state: RCAState, result: ActionResult) -> RCAState:
    """每次 action 执行后将结果写入 state。

    更新内容：
    1. visited_entities
    2. visited_edges
    3. evidence
    4. action_history
    5. reasoning_trace
    6. recent_observations
    7. hypotheses / rejected_hypotheses
    """
    before_entity = state.current_entity

    # 新发现的实体
    for entity in result.new_entities:
        if entity.id not in state.visited_entities:
            state.visited_entities[entity.id] = entity

    # 新发现的边
    for edge in result.new_edges:
        if edge.id and edge.id not in state.visited_edges:
            state.visited_edges[edge.id] = edge

    # 新证据
    for ev in result.evidence:
        if ev.id not in state.evidence:
            state.evidence[ev.id] = ev

    # 异常标签
    for label in result.anomaly_labels:
        state.hypotheses.append(label)
    for hypothesis in result.possible_hypotheses:
        state.hypotheses.append(hypothesis)

    # 推理步骤
    step = ReasoningStep(
        step_id=state.step_count + 1,
        action_name=result.action_name,
        entity_before=before_entity,
        entity_after=state.current_entity,
        observation=result.observation,
        added_entity_ids=[e.id for e in result.new_entities],
        added_edge_ids=[e.id for e in result.new_edges if e.id],
        evidence_ids=[e.id for e in result.evidence],
        selected_next_entity_ids=[e.id for e in result.recommended_focus],
        available_action_names=result.recommended_followups,
        status=result.status,
    )

    state.reasoning_trace.append(step)
    state.action_history.append(step.model_dump())

    # 保留最近 5 条 observation
    state.recent_observations.append(result.observation)
    state.recent_observations = state.recent_observations[-5:]

    state.step_count += 1

    return state


def mark_entity_exhausted(state: RCAState, entity_id: str) -> None:
    """标记某实体为 exhausted（当前路径已走不通）。"""
    state.exhausted_entities.add(entity_id)


def is_entity_exhausted(state: RCAState, entity_id: str) -> bool:
    return entity_id in state.exhausted_entities
