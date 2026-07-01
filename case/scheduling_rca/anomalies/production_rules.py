"""生产异常规则。"""

from __future__ import annotations

from typing import Any


def judge_production_shortage(
    required_quantity: float,
    produced_quantity: float,
) -> dict[str, Any] | None:
    """判断生产产出不足。"""
    if required_quantity > 0 and produced_quantity < required_quantity:
        gap = required_quantity - produced_quantity
        return {
            "anomaly_type": "ProductionShortage",
            "severity": gap,
            "facts": {
                "required_quantity": required_quantity,
                "produced_quantity": produced_quantity,
                "gap": gap,
            },
        }
    return None


def judge_no_production(produced_quantity: float) -> dict[str, Any] | None:
    """判断是否有生产产出。"""
    if produced_quantity <= 0:
        return {"anomaly_type": "ZeroProduction", "severity": 1.0}
    return None


def judge_task_production_diff(
    task_produced: float,
    baseline_produced: float,
) -> dict[str, Any] | None:
    """比较当前 task 与对照 task 的生产差异。"""
    if baseline_produced > 0 and task_produced < baseline_produced:
        diff = baseline_produced - task_produced
        return {
            "anomaly_type": "ProductionDecline",
            "severity": diff,
            "facts": {
                "task_produced": task_produced,
                "baseline_produced": baseline_produced,
                "decline": diff,
            },
        }
    return None
