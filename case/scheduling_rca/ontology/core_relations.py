"""核心关系类型定义。

所有关系类型与现有 graph_builder.py 中的 Neo4j 关系严格对齐。
"""

from __future__ import annotations


class RelationType:
    # ── Task 相关 ──
    EVALUATES_ORDER = "EVALUATES_ORDER"         # Task → Order
    DELIVERS_ORDER = "DELIVERS_ORDER"           # Task → Order（含 is_late, delay_days, quantity）
    DELIVERS_ITEM = "DELIVERS_ITEM"             # Task → Item
    PRODUCES_ON = "PRODUCES_ON"                 # Task → Machine
    HAS_DELAY_COST_FOR = "HAS_DELAY_COST_FOR"   # Task → Order（含 backlog_cost, delayed_quantity）
    HAS_LOG = "HAS_LOG"                         # Task → BusinessLog

    # ── Order 相关 ──
    DEMANDS_ITEM = "DEMANDS_ITEM"               # Order → Item（含 quantity, priority）
    DELIVERED_ITEM = "DELIVERED_ITEM"           # Order → Item

    # ── Item 相关 ──
    REQUIRES_MATERIAL = "REQUIRES_MATERIAL"     # Item → Item（BOM，含 input_quantity, output_quantity）
    CAN_BE_SUBSTITUTED_BY = "CAN_BE_SUBSTITUTED_BY"   # Item → Item（替代主数据）
    SUBSTITUTED_BY_IN_TASK = "SUBSTITUTED_BY_IN_TASK" # Item → Item（task 中实际替代）
    CAN_RUN_ON = "CAN_RUN_ON"                   # Item → Machine（含 yield_value）
    REQUIRES_TOOL = "REQUIRES_TOOL"             # Item → Tool

    # ── Machine 相关 ──
    PRODUCES_ITEM = "PRODUCES_ITEM"             # Machine → Item（含 produced_quantity, production_day）
    USES_TOOL_IN_TASK = "USES_TOOL_IN_TASK"     # Machine → Tool

    # ── BusinessLog 相关 ──
    MENTIONS_ITEM = "MENTIONS_ITEM"             # BusinessLog → Item

    @classmethod
    def all_types(cls) -> list[str]:
        return [
            cls.EVALUATES_ORDER,
            cls.DELIVERS_ORDER,
            cls.DELIVERS_ITEM,
            cls.PRODUCES_ON,
            cls.HAS_DELAY_COST_FOR,
            cls.HAS_LOG,
            cls.DEMANDS_ITEM,
            cls.DELIVERED_ITEM,
            cls.REQUIRES_MATERIAL,
            cls.CAN_BE_SUBSTITUTED_BY,
            cls.SUBSTITUTED_BY_IN_TASK,
            cls.CAN_RUN_ON,
            cls.REQUIRES_TOOL,
            cls.PRODUCES_ITEM,
            cls.USES_TOOL_IN_TASK,
            cls.MENTIONS_ITEM,
        ]

    # ── entity_type → 从该实体出发的关系 ──
    _outgoing: dict[str, list[str]] = {
        "Task": [EVALUATES_ORDER, DELIVERS_ORDER, DELIVERS_ITEM, PRODUCES_ON, HAS_DELAY_COST_FOR, HAS_LOG],
        "Order": [DEMANDS_ITEM, DELIVERED_ITEM],
        "Item": [REQUIRES_MATERIAL, CAN_BE_SUBSTITUTED_BY, SUBSTITUTED_BY_IN_TASK, CAN_RUN_ON, REQUIRES_TOOL],
        "Machine": [PRODUCES_ITEM, USES_TOOL_IN_TASK],
        "Tool": [],
        "BusinessLog": [MENTIONS_ITEM],
    }

    @classmethod
    def outgoing(cls, entity_type: str) -> list[str]:
        return cls._outgoing.get(entity_type, [])
