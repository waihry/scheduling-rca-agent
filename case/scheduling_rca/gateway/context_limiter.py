"""上下文限制器：控制每轮暴露给 LLM 的上下文大小。"""

from __future__ import annotations

from typing import Any

from ..ontology.action_schemas import EntityRef
from ..state.rca_state import RCAState


def limit_observations(state: RCAState, max_count: int = 5) -> list[str]:
    """只返回最近 N 条 observation。"""
    return state.recent_observations[-max_count:]


def limit_frontier(state: RCAState, top_n: int = 5) -> list[EntityRef]:
    """只返回 Top-N frontier 实体。"""
    from .entity_ranker import rank_entities, select_top
    ranked = rank_entities(state.frontier_entities, state.question_intent or "general_rca")
    return select_top(ranked, top_n)


def limit_evidence_summary(state: RCAState, max_count: int = 10) -> list[dict[str, Any]]:
    """只返回最近 N 条 evidence 的摘要。"""
    evidence_ids = list(state.evidence.keys())[-max_count:]
    return [
        {
            "id": ev_id,
            "type": state.evidence[ev_id].evidence_type,
            "description": state.evidence[ev_id].description[:150],
        }
        for ev_id in evidence_ids
    ]


def trim_long_text(text: str, max_length: int = 500) -> str:
    """截断长文本。"""
    if len(text) <= max_length:
        return text
    return text[:max_length] + f"...(截断，总长 {len(text)} 字符)"


def trim_entity_list(entities: list[EntityRef], max_count: int = 10) -> list[dict[str, Any]]:
    """裁剪实体列表为简要 dict 列表。"""
    return [
        {"id": e.id, "type": e.type, "label": e.label, "summary": e.summary}
        for e in entities[:max_count]
    ]
