"""前沿实体管理：候选但尚未探索的节点的排序、添加、裁剪。"""

from __future__ import annotations

from ..ontology.action_schemas import ActionResult, EntityRef
from .rca_state import RCAState


def update_frontier(state: RCAState, result: ActionResult) -> None:
    """将 action 结果中新发现的实体加入 frontier。

    - 跳过已在 visited_entities 中的实体
    - 跳过已在 exhausted_entities 中的实体
    - 跳过已在 frontier 中的实体（按 id 去重）
    """
    existing_ids = {e.id for e in state.frontier_entities}
    visited_ids = set(state.visited_entities.keys())

    for entity in result.new_entities:
        if entity.id in visited_ids:
            continue
        if entity.id in state.exhausted_entities:
            continue
        if entity.id in existing_ids:
            continue
        state.frontier_entities.append(entity)
        existing_ids.add(entity.id)

    # 也加入 recommended_focus 中的实体
    for entity in result.recommended_focus:
        if entity.id in visited_ids:
            continue
        if entity.id in state.exhausted_entities:
            continue
        if entity.id in existing_ids:
            continue
        state.frontier_entities.append(entity)
        existing_ids.add(entity.id)


def rank_frontier(state: RCAState) -> list[EntityRef]:
    """对 frontier 实体排序。

    排序依据：
    1. visual.severity（critical > warning > normal）
    2. 是否有 anomaly_labels 关联
    3. summary 中的数值字段（delay_cost, shortage_quantity 等）
    """
    def _rank_key(entity: EntityRef) -> float:
        score = 0.0

        # severity 权重
        severity = entity.visual.get("severity", "normal")
        severity_weight = {"critical": 100.0, "warning": 50.0, "normal": 0.0}
        score += severity_weight.get(severity, 0.0)

        # summary 中的关键数值
        for key, weight in [
            ("shortage_quantity", 10.0),
            ("delay_cost", 8.0),
            ("backlog_cost", 7.0),
            ("gap", 5.0),
            ("late_days", 5.0),
            ("required_quantity", 3.0),
            ("swap_count", 4.0),
            ("load_ratio", 3.0),
        ]:
            val = entity.summary.get(key)
            if val is not None:
                try:
                    score += float(val) * weight
                except (TypeError, ValueError):
                    pass

        return score

    state.frontier_entities.sort(key=_rank_key, reverse=True)
    return state.frontier_entities


def get_top_frontier(state: RCAState, top_n: int = 5) -> list[EntityRef]:
    """获取排序后的 Top-N frontier 实体。"""
    ranked = rank_frontier(state)
    return ranked[:top_n]


def remove_from_frontier(state: RCAState, entity_id: str) -> None:
    """从 frontier 中移除指定实体。"""
    state.frontier_entities = [e for e in state.frontier_entities if e.id != entity_id]


def consume_frontier_entity(state: RCAState, entity_id: str) -> EntityRef | None:
    """消费一个 frontier 实体：从 frontier 移除并返回。"""
    for i, entity in enumerate(state.frontier_entities):
        if entity.id == entity_id:
            state.frontier_entities.pop(i)
            return entity
    return None
