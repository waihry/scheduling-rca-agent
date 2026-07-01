"""替代异常规则。"""

from __future__ import annotations

from typing import Any


def judge_substitution_occurred(substitute_count: int, substitute_cost: float) -> dict[str, Any] | None:
    """判断替代是否发生及其影响。"""
    if substitute_count > 0:
        severity = substitute_count + (substitute_cost * 0.01 if substitute_cost else 0)
        return {
            "anomaly_type": "SubstitutionOccurred",
            "severity": severity,
            "facts": {
                "substitute_count": substitute_count,
                "substitute_cost": substitute_cost,
            },
        }
    return None


def judge_no_substitution_available(original_has_sub: bool) -> dict[str, Any] | None:
    """判断原始物料是否有可替代物料。"""
    if not original_has_sub:
        return {"anomaly_type": "NoSubstitutionAvailable"}
    return None
