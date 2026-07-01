"""核心实体类型定义。

CostResult、DeliveryResult、ProductionResult 等结果实体不作为核心节点，
它们更适合作为关系属性或 evidence。核心实体只有 6 个：
  Task, Order, Item, Machine, Tool, BusinessLog
"""

from __future__ import annotations


class EntityType:
    TASK = "Task"
    ORDER = "Order"
    ITEM = "Item"
    MACHINE = "Machine"
    TOOL = "Tool"
    BUSINESS_LOG = "BusinessLog"

    @classmethod
    def all_types(cls) -> list[str]:
        return [cls.TASK, cls.ORDER, cls.ITEM, cls.MACHINE, cls.TOOL, cls.BUSINESS_LOG]
