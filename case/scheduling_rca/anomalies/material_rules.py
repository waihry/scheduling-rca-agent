"""物料异常规则。"""

from __future__ import annotations

from typing import Any


def judge_material_shortage(
    required_quantity: float,
    inventory_quantity: float,
    substitute_quantity: float = 0.0,
    produced_quantity: float = 0.0,
) -> dict[str, Any] | None:
    """判断物料短缺。"""
    available = inventory_quantity + substitute_quantity + produced_quantity
    if required_quantity > available:
        shortage = required_quantity - available
        return {
            "anomaly_type": "MaterialShortage",
            "severity": shortage,
            "facts": {
                "required_quantity": required_quantity,
                "inventory_quantity": inventory_quantity,
                "substitute_quantity": substitute_quantity,
                "produced_quantity": produced_quantity,
                "shortage_quantity": shortage,
            },
        }
    return None


def judge_no_inventory(inventory_quantity: float) -> dict[str, Any] | None:
    """判断是否无库存。"""
    if inventory_quantity <= 0:
        return {"anomaly_type": "ZeroInventory", "severity": 1.0}
    return None


def judge_no_bom_materials(bom_count: int) -> dict[str, Any] | None:
    """判断是否无 BOM 材料。"""
    if bom_count == 0:
        return {"anomaly_type": "NoBomMaterials"}
    return None
