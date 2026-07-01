"""实体解析器：从用户问题和参数中定位初始实体。"""

from __future__ import annotations

from typing import Any

from ..ontology.action_schemas import EntityRef
from ..ontology.core_entities import EntityType
from ..graph.evidence_projection import entity_ref


def resolve_initial_entity(question: str, params: dict[str, Any]) -> EntityRef:
    """解析初始实体。

    优先级：task_id > order_code > item_code > machine_code > tool_code
    如果都没有，尝试从问题文本中提取。
    """
    task_id = params.get("task_id")
    if task_id is not None:
        return entity_ref(
            EntityType.TASK,
            str(task_id),
            label=f"Task {task_id}",
            extra_key={"task_id": int(task_id)},
            visual={
                "group": "Task",
                "status": "current",
                "severity": "normal",
                "display_label": f"Task {task_id}",
            },
        )

    order_code = params.get("order_code")
    if order_code:
        return entity_ref(
            EntityType.ORDER,
            str(order_code),
            extra_key={"order_code": order_code},
            visual={"group": "Order", "status": "current", "severity": "normal",
                    "display_label": f"Order {order_code}"},
        )

    item_code = params.get("item_code")
    if item_code:
        return entity_ref(
            EntityType.ITEM,
            str(item_code),
            extra_key={"item_code": item_code},
            visual={"group": "Item", "status": "current", "severity": "normal",
                    "display_label": f"Item {item_code}"},
        )

    machine_code = params.get("machine_code")
    if machine_code:
        return entity_ref(
            EntityType.MACHINE,
            str(machine_code),
            extra_key={"machine_code": machine_code},
            visual={"group": "Machine", "status": "current", "severity": "normal",
                    "display_label": f"Machine {machine_code}"},
        )

    tool_code = params.get("tool_code")
    if tool_code:
        return entity_ref(
            EntityType.TOOL,
            str(tool_code),
            extra_key={"tool_code": tool_code},
            visual={"group": "Tool", "status": "current", "severity": "normal",
                    "display_label": f"Tool {tool_code}"},
        )

    # 最后尝试从问题文本中提取 task_id
    import re
    task_match = re.search(r'task[_\s]*(\d{16,20})', question, re.IGNORECASE)
    if task_match:
        resolved_task_id = int(task_match.group(1))
        return entity_ref(
            EntityType.TASK,
            str(resolved_task_id),
            label=f"Task {resolved_task_id}",
            extra_key={"task_id": resolved_task_id},
            visual={"group": "Task", "status": "current", "severity": "normal",
                    "display_label": f"Task {resolved_task_id}"},
        )

    # 无法解析时返回一个未知实体
    return entity_ref(
        "Unknown",
        "unknown",
        label="Unknown Entity",
        visual={"group": "Unknown", "status": "current", "severity": "warning",
                "display_label": "未知实体"},
    )


def classify_question_intent(question: str) -> str:
    """分类问题意图。

    Returns:
        delay_cost_rca / cost_rca / substitution_rca / setup_rca /
        material_rca / production_rca / order_coverage_rca / general_rca
    """
    text = question.lower()

    if any(kw in question for kw in ["延误", "延期", "delay"]):
        return "delay_rca"
    if any(kw in question for kw in ["成本", "cost"]):
        return "cost_rca"
    if any(kw in question for kw in ["替代", "substitution"]):
        return "substitution_rca"
    if any(kw in question for kw in ["换型", "切换", "setup", "switch"]):
        return "setup_rca"
    if any(kw in question for kw in ["物料", "材料", "原料", "material", "bom"]):
        return "material_rca"
    if any(kw in question for kw in ["生产", "产量", "产出", "production"]):
        return "production_rca"
    if any(kw in question for kw in ["订单", "交付", "覆盖", "欠交", "order", "delivery", "coverage"]):
        return "order_coverage_rca"
    if any(kw in question for kw in ["机器", "设备", "machine"]):
        return "resource_rca"
    if any(kw in question for kw in ["库存", "holding", "inventory"]):
        return "holding_rca"

    return "general_rca"
