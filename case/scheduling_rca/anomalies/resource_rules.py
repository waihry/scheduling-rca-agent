"""资源异常规则。"""

from __future__ import annotations

from typing import Any


def judge_machine_capacity(load: float, capacity: float) -> dict[str, Any] | None:
    """判断机器容量约束。"""
    if capacity > 0 and load > capacity:
        overflow = load - capacity
        return {
            "anomaly_type": "MachineCapacityConstraint",
            "severity": overflow,
            "facts": {"load": load, "capacity": capacity, "overflow": overflow},
        }
    return None


def judge_machine_high_load(load_ratio: float) -> dict[str, Any] | None:
    """判断机器高负载。"""
    if load_ratio > 0.85:
        return {"anomaly_type": "HighMachineLoad", "severity": load_ratio}
    return None


def judge_no_machine_binding(machine_count: int) -> dict[str, Any] | None:
    """判断物料无机器绑定。"""
    if machine_count == 0:
        return {"anomaly_type": "NoMachineBinding", "severity": 1.0}
    return None


def judge_tool_capacity_constraint(usage_ratio: float) -> dict[str, Any] | None:
    """判断工装容量不足。"""
    if usage_ratio > 0.85:
        return {"anomaly_type": "ToolCapacityConstraint", "severity": usage_ratio}
    return None


def judge_no_tool_binding(tool_count: int) -> dict[str, Any] | None:
    """判断物料无工装绑定。"""
    if tool_count == 0:
        return {"anomaly_type": "NoToolBinding", "severity": 1.0}
    return None
