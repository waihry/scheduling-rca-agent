"""成本异常规则 — 解释成本事实，不查数据。"""

from __future__ import annotations

from typing import Any


def judge_cost_profile(costs: dict[str, float]) -> list[dict[str, Any]]:
    """根据成本结构判断主要成本类型。

    Returns:
        anomaly labels，例如 DelayCostPresent, SetupCostDominant, NoCostEvidence
    """
    labels: list[dict[str, Any]] = []
    total = costs.get("total_cost", 0)

    if total == 0 and all(v == 0 for v in costs.values()):
        labels.append({"anomaly_type": "NoCostEvidence", "severity": 0})
        return labels

    delay = costs.get("delay_cost", 0)
    setup = costs.get("setup_cost", 0)
    holding = costs.get("holding_cost", 0)
    substitution = costs.get("substitution_cost", 0)
    production = costs.get("production_cost", 0)

    if delay > 0:
        labels.append({"anomaly_type": "DelayCostPresent", "severity": delay, "ratio": delay / total if total else 0})

    if substitution > 0:
        labels.append({"anomaly_type": "SubstitutionCostPresent", "severity": substitution})

    # 主要成本驱动项
    items = {"delay_cost": delay, "setup_cost": setup, "holding_cost": holding,
             "substitution_cost": substitution, "production_cost": production}
    sorted_items = sorted([(k, v) for k, v in items.items() if v > 0], key=lambda x: x[1], reverse=True)

    if sorted_items:
        dominant_type = sorted_items[0][0]
        dominant_value = sorted_items[0][1]
        if dominant_type == "setup_cost" and dominant_value > 0:
            labels.append({"anomaly_type": "SetupCostDominant", "severity": dominant_value})
        if dominant_type == "holding_cost" and dominant_value > 0:
            labels.append({"anomaly_type": "HoldingCostDominant", "severity": dominant_value})

    return labels


def judge_delay_cost_present(delay_cost: float) -> dict[str, Any] | None:
    """判断是否存在延期成本。"""
    if delay_cost > 0:
        return {"anomaly_type": "DelayCostPresent", "severity": delay_cost}
    return None


def judge_setup_cost_risk(swap_count: int, setup_cost: float) -> dict[str, Any] | None:
    """判断换型成本风险。"""
    if swap_count > 5 and setup_cost > 0:
        return {
            "anomaly_type": "SetupCostRisk",
            "severity": swap_count * setup_cost,
            "facts": {"swap_count": swap_count, "setup_cost": setup_cost},
        }
    return None
