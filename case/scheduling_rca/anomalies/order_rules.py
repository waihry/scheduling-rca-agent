"""订单异常规则。"""

from __future__ import annotations

from typing import Any


def judge_order_coverage(required_quantity: float, delivered_quantity: float) -> dict[str, Any] | None:
    """判断订单覆盖异常。"""
    if required_quantity > delivered_quantity:
        shortage = required_quantity - delivered_quantity
        return {
            "anomaly_type": "OrderNotCovered",
            "severity": shortage,
            "facts": {
                "required_quantity": required_quantity,
                "delivered_quantity": delivered_quantity,
                "shortage_quantity": shortage,
            },
        }
    return None


def judge_late_delivery(delay_days: float) -> dict[str, Any] | None:
    """判断交付晚交异常。"""
    if delay_days > 0:
        return {
            "anomaly_type": "LateDelivery",
            "severity": delay_days,
            "facts": {"delay_days": delay_days},
        }
    return None


def judge_delivery_mapping_issue(delivery_codes: int, matched_codes: int) -> dict[str, Any] | None:
    """判断交付映射异常。"""
    if delivery_codes > matched_codes:
        return {
            "anomaly_type": "DeliveryMappingIssue",
            "severity": delivery_codes - matched_codes,
            "facts": {
                "delivery_order_codes": delivery_codes,
                "matched_original_codes": matched_codes,
            },
        }
    return None
