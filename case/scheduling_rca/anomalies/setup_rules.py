"""换型异常规则。"""

from __future__ import annotations

from typing import Any


def judge_frequent_item_switch(item_swap_count: int, threshold: int = 10) -> dict[str, Any] | None:
    """判断物料切换频率异常。"""
    if item_swap_count > threshold:
        return {
            "anomaly_type": "FrequentItemSwitch",
            "severity": item_swap_count,
            "facts": {"item_swap_count": item_swap_count},
        }
    return None


def judge_frequent_tool_switch(tool_swap_count: int, threshold: int = 5) -> dict[str, Any] | None:
    """判断工装切换频率异常。"""
    if tool_swap_count > threshold:
        return {
            "anomaly_type": "FrequentToolSwitch",
            "severity": tool_swap_count,
            "facts": {"tool_swap_count": tool_swap_count},
        }
    return None


def judge_setup_cost_risk(
    item_swaps: int,
    tool_swaps: int,
    setup_cost: float,
) -> dict[str, Any] | None:
    """综合判断换型成本风险。"""
    total_swaps = item_swaps + tool_swaps
    if total_swaps > 5 and setup_cost > 0:
        return {
            "anomaly_type": "SetupCostRisk",
            "severity": total_swaps * setup_cost,
            "facts": {
                "item_swaps": item_swaps,
                "tool_swaps": tool_swaps,
                "total_swaps": total_swaps,
                "setup_cost": setup_cost,
            },
        }
    return None
