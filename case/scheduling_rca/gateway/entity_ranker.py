"""实体排序器：对 action 返回的多个候选实体进行排序和裁剪。"""

from __future__ import annotations

from ..ontology.action_schemas import EntityRef


def rank_entities(
    entities: list[EntityRef],
    question_intent: str = "general_rca",
) -> list[EntityRef]:
    """对候选实体按相关性排序。

    排序依据（从高到低优先级）：
    1. visual.severity（critical > warning > normal）
    2. 关联异常标签数量
    3. 成本贡献
    4. 缺口数量
    """
    def _score(entity: EntityRef) -> float:
        score = 0.0

        # severity 权重
        severity = entity.visual.get("severity", "normal")
        severity_weight = {"critical": 100.0, "warning": 50.0, "normal": 0.0}
        score += severity_weight.get(str(severity), 0.0)

        # summary 中的价值信号
        signal_weights = {
            "shortage_quantity": 10.0,
            "delay_cost": 8.0,
            "backlog_cost": 7.0,
            "coverage_gap": 6.0,
            "delay_days": 5.0,
            "late_quantity": 4.0,
            "required_quantity": 3.0,
            "item_swap_count": 2.0,
            "tool_swap_count": 2.0,
            "load_ratio": 2.0,
            "produced_quantity": 1.0,
            "inventory_quantity": -0.5,  # 库存多反而是好事
        }

        for key, weight in signal_weights.items():
            val = entity.summary.get(key)
            if val is not None:
                try:
                    score += float(val) * weight
                except (TypeError, ValueError):
                    pass

        # 类型匹配加成
        intent_type_map = {
            "delay_rca": ["Order", "Task"],
            "cost_rca": ["Task"],
            "material_rca": ["Item"],
            "production_rca": ["Item", "Machine"],
            "resource_rca": ["Machine", "Tool"],
            "order_coverage_rca": ["Order", "Item"],
            "substitution_rca": ["Item"],
            "holding_rca": ["Item"],
        }
        preferred_types = intent_type_map.get(question_intent, [])
        if entity.type in preferred_types:
            score += 20.0

        return score

    return sorted(entities, key=_score, reverse=True)


def select_top(entities: list[EntityRef], top_n: int = 5) -> list[EntityRef]:
    """选出 Top-N 个最高分实体。"""
    return entities[:top_n]
