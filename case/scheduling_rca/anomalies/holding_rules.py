"""库存持有异常规则。"""

from __future__ import annotations

from typing import Any


def judge_holding_cost_risk(
    production_day_delta: float,
    delivery_day_delta: float,
    holding_cost: float,
) -> dict[str, Any] | None:
    """判断库存持有成本风险。生产日期远早于交付日期时触发。"""
    if production_day_delta > 3 and holding_cost > 0:
        return {
            "anomaly_type": "HoldingCostRisk",
            "severity": production_day_delta * holding_cost,
            "facts": {
                "production_day_delta": production_day_delta,
                "delivery_day_delta": delivery_day_delta,
                "holding_cost": holding_cost,
            },
        }
    return None


def judge_excess_inventory(inventory_quantity: float, required_quantity: float) -> dict[str, Any] | None:
    """判断库存过剩（库存远大于需求）。"""
    if required_quantity > 0 and inventory_quantity > required_quantity * 3:
        return {
            "anomaly_type": "ExcessInventory",
            "severity": inventory_quantity - required_quantity,
            "facts": {
                "inventory_quantity": inventory_quantity,
                "required_quantity": required_quantity,
            },
        }
    return None
