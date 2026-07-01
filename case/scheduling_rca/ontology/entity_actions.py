"""实体 → Action 映射表。

Action 按实体组织，不按异常组织。不同异常复用相同的实体事实查询。
每个 action 对应一个具体的图谱查询或 SQL binding 调用。
"""

from __future__ import annotations

from .core_entities import EntityType

# ── 核心映射：每个实体类型可用的 action 列表 ──

ENTITY_ACTIONS: dict[str, list[str]] = {
    EntityType.TASK: [
        "inspect_cost_profile",
        "list_related_orders",
        "list_delay_cost_orders",
        "list_late_delivery_orders",
        "list_uncovered_orders",
        "list_task_delivery_relations",
        "list_task_production_relations",
        "list_task_substitution_relations",
        "inspect_task_logs",
        "diagnose_task_data_presence",
        "diagnose_cost_mapping",
    ],

    EntityType.ORDER: [
        "inspect_order_demand",
        "inspect_order_deliveries",
        "inspect_order_delay_cost",
        "calculate_order_coverage_gap",
        "rank_order_items",
        "diagnose_delivery_mapping",
    ],

    EntityType.ITEM: [
        "inspect_item_inventory",
        "inspect_item_bom_materials",
        "calculate_bom_material_requirements",
        "calculate_bom_material_shortage",
        "inspect_item_substitutions",
        "inspect_task_substitution_for_item",
        "inspect_item_production",
        "inspect_item_resources",
        "inspect_item_logs",
    ],

    EntityType.MACHINE: [
        "inspect_machine_production_sequence",
        "inspect_machine_load",
        "inspect_machine_calendar",
        "inspect_machine_item_switches",
        "inspect_machine_tool_switches",
    ],

    EntityType.TOOL: [
        "inspect_tool_usage",
        "inspect_tool_availability",
    ],

    EntityType.BUSINESS_LOG: [
        "inspect_log_detail",
        "jump_to_mentioned_entities",
    ],
}

# ── Action 元数据 ──

ACTION_META: dict[str, dict] = {
    # Task actions
    "inspect_cost_profile": {
        "label": "查看任务成本结构",
        "description": "读取 Task 节点的完整成本属性（delay_cost, setup_cost, holding_cost, substitution_cost, production_cost, total_cost），返回成本占比排序。",
        "entity_type": "Task",
        "returns": ["EntityRef(Task)", "EvidenceRef"],
        "next_entity_types": ["Order"],
    },
    "list_related_orders": {
        "label": "查看任务关联订单",
        "description": "查询当前 Task 通过 EVALUATES_ORDER / DELIVERS_ORDER / HAS_DELAY_COST_FOR 关联的所有 Order。",
        "entity_type": "Task",
        "returns": ["EntityRef(Order)", "EdgeRef"],
        "next_entity_types": ["Order"],
    },
    "list_delay_cost_orders": {
        "label": "查看延期成本订单",
        "description": "查询当前 Task 通过 HAS_DELAY_COST_FOR 关联的延期成本明细订单。",
        "entity_type": "Task",
        "returns": ["EntityRef(Order)", "EdgeRef(HAS_DELAY_COST_FOR)", "EvidenceRef"],
        "next_entity_types": ["Order"],
    },
    "list_late_delivery_orders": {
        "label": "查看晚交订单",
        "description": "查询当前 Task 下 DELIVERS_ORDER 关系中 is_late=true 或 delay_days>0 的订单。",
        "entity_type": "Task",
        "returns": ["EntityRef(Order)", "EdgeRef(DELIVERS_ORDER)", "EvidenceRef"],
        "next_entity_types": ["Order"],
    },
    "list_uncovered_orders": {
        "label": "查看未覆盖订单",
        "description": "查询订单需求量大于交付量的未覆盖订单。只说明覆盖异常，不直接等于延期成本根因。",
        "entity_type": "Task",
        "returns": ["EntityRef(Order)", "EvidenceRef"],
        "next_entity_types": ["Order"],
    },
    "list_task_delivery_relations": {
        "label": "查看任务交付关系",
        "description": "查询当前 Task 的所有 DELIVERS_ORDER 交付关系及其属性（quantity, is_late, delay_days）。",
        "entity_type": "Task",
        "returns": ["EdgeRef(DELIVERS_ORDER)"],
        "next_entity_types": ["Order"],
    },
    "list_task_production_relations": {
        "label": "查看任务生产关系",
        "description": "查询当前 Task 通过 PRODUCES_ON → Machine → PRODUCES_ITEM → Item 的完整生产链。",
        "entity_type": "Task",
        "returns": ["EntityRef(Machine)", "EntityRef(Item)", "EdgeRef"],
        "next_entity_types": ["Machine", "Item"],
    },
    "list_task_substitution_relations": {
        "label": "查看任务替代关系",
        "description": "查询当前 Task 中实际发生的替代执行结果（SUBSTITUTED_BY_IN_TASK）。",
        "entity_type": "Task",
        "returns": ["EntityRef(Item)", "EdgeRef(SUBSTITUTED_BY_IN_TASK)"],
        "next_entity_types": ["Item"],
    },
    "inspect_task_logs": {
        "label": "查看任务业务日志",
        "description": "查询当前 Task 通过 HAS_LOG 关联的 BusinessLog，以及日志中 MENTIONS_ITEM 提到的物料。",
        "entity_type": "Task",
        "returns": ["EntityRef(BusinessLog)", "EntityRef(Item)", "EvidenceRef"],
        "next_entity_types": ["BusinessLog", "Item"],
    },
    "diagnose_task_data_presence": {
        "label": "诊断任务数据存在性",
        "description": "检查 SQLite 原始库中当前 task 在关键表（algorithm_task, biz_cost_result, biz_order_delivery_result, biz_machine_production_result, business_log）中的记录是否存在。",
        "entity_type": "Task",
        "risk_level": "diagnostic",
        "returns": ["EvidenceRef"],
        "next_entity_types": [],
    },
    "diagnose_cost_mapping": {
        "label": "诊断成本映射",
        "description": "对比 SQLite biz_cost_result 与 Neo4j Task 节点的成本字段，诊断映射是否完整。",
        "entity_type": "Task",
        "risk_level": "diagnostic",
        "returns": ["EvidenceRef"],
        "next_entity_types": [],
    },

    # Order actions
    "inspect_order_demand": {
        "label": "查看订单需求",
        "description": "查询 Order 节点的属性及其通过 DEMANDS_ITEM 关联的物料需求行。",
        "entity_type": "Order",
        "returns": ["EntityRef(Item)", "EdgeRef(DEMANDS_ITEM)", "EvidenceRef"],
        "next_entity_types": ["Item"],
    },
    "inspect_order_deliveries": {
        "label": "查看订单交付",
        "description": "查询指定 Order 在当前 Task 下的 DELIVERS_ORDER 交付关系和 DELIVERED_ITEM。",
        "entity_type": "Order",
        "returns": ["EdgeRef(DELIVERS_ORDER)", "EdgeRef(DELIVERED_ITEM)", "EvidenceRef"],
        "next_entity_types": ["Item"],
    },
    "inspect_order_delay_cost": {
        "label": "查看订单延期成本",
        "description": "查询指定 Order 的 HAS_DELAY_COST_FOR 关系属性（backlog_cost, delayed_quantity, delay_days）。",
        "entity_type": "Order",
        "returns": ["EdgeRef(HAS_DELAY_COST_FOR)", "EvidenceRef"],
        "next_entity_types": [],
    },
    "calculate_order_coverage_gap": {
        "label": "计算订单覆盖缺口",
        "description": "计算订单需求量与交付量的差值（需求 - 交付 = 缺口）。",
        "entity_type": "Order",
        "returns": ["EvidenceRef"],
        "next_entity_types": ["Item"],
    },
    "rank_order_items": {
        "label": "排序订单物料",
        "description": "按需求量降序排列该订单的需求物料。",
        "entity_type": "Order",
        "returns": ["EntityRef(Item)", "EvidenceRef"],
        "next_entity_types": ["Item"],
    },
    "diagnose_delivery_mapping": {
        "label": "诊断交付映射",
        "description": "检查 DeliveryResult.order_code 是否能直接映射到原始 Order.order_code，诊断映射异常。",
        "entity_type": "Order",
        "risk_level": "diagnostic",
        "returns": ["EvidenceRef"],
        "next_entity_types": [],
    },

    # Item actions
    "inspect_item_inventory": {
        "label": "查看物料库存",
        "description": "查询 Item 节点的库存属性（inventory_quantity, inventory_rows）。",
        "entity_type": "Item",
        "returns": ["EvidenceRef"],
        "next_entity_types": [],
    },
    "inspect_item_bom_materials": {
        "label": "查看物料BOM",
        "description": "查询成品 Item 通过 REQUIRES_MATERIAL 关联的输入物料及 BOM 用量。",
        "entity_type": "Item",
        "returns": ["EntityRef(Item)", "EdgeRef(REQUIRES_MATERIAL)", "EvidenceRef"],
        "next_entity_types": ["Item"],
    },
    "calculate_bom_material_requirements": {
        "label": "计算BOM原料需求",
        "description": "根据订单需求量和 BOM 单耗计算上游原料需求量。",
        "entity_type": "Item",
        "returns": ["EvidenceRef"],
        "next_entity_types": ["Item"],
    },
    "calculate_bom_material_shortage": {
        "label": "计算原料短缺",
        "description": "结合原料需求、库存、替代可用量和任务产出判断原料短缺。",
        "entity_type": "Item",
        "returns": ["EvidenceRef"],
        "next_entity_types": [],
    },
    "inspect_item_substitutions": {
        "label": "查看物料替代主数据",
        "description": "查询 Item 通过 CAN_BE_SUBSTITUTED_BY 关联的可替代物料。",
        "entity_type": "Item",
        "returns": ["EntityRef(Item)", "EdgeRef(CAN_BE_SUBSTITUTED_BY)"],
        "next_entity_types": ["Item"],
    },
    "inspect_task_substitution_for_item": {
        "label": "查看物料任务替代执行",
        "description": "查询指定 Item 在当前 Task 中实际的替代执行结果（SUBSTITUTED_BY_IN_TASK）。",
        "entity_type": "Item",
        "returns": ["EntityRef(Item)", "EdgeRef(SUBSTITUTED_BY_IN_TASK)", "EvidenceRef"],
        "next_entity_types": ["Item"],
    },
    "inspect_item_production": {
        "label": "查看物料生产结果",
        "description": "查询指定 Item 在当前 Task 中的 PRODUCES_ITEM 生产关系和产出数量。",
        "entity_type": "Item",
        "returns": ["EntityRef(Machine)", "EdgeRef(PRODUCES_ITEM)", "EvidenceRef"],
        "next_entity_types": ["Machine"],
    },
    "inspect_item_resources": {
        "label": "查看物料资源",
        "description": "查询指定 Item 通过 CAN_RUN_ON / REQUIRES_TOOL 关联的设备和工装。",
        "entity_type": "Item",
        "returns": ["EntityRef(Machine)", "EntityRef(Tool)", "EdgeRef"],
        "next_entity_types": ["Machine", "Tool"],
    },
    "inspect_item_logs": {
        "label": "查看物料相关日志",
        "description": "查询 MENTIONS_ITEM 指定物料的 BusinessLog。",
        "entity_type": "Item",
        "returns": ["EntityRef(BusinessLog)", "EvidenceRef"],
        "next_entity_types": ["BusinessLog"],
    },

    # Machine actions
    "inspect_machine_production_sequence": {
        "label": "查看机器生产序列",
        "description": "查询 Machine 在当前 Task 中的 PRODUCES_ITEM 生产序列。",
        "entity_type": "Machine",
        "returns": ["EntityRef(Item)", "EdgeRef(PRODUCES_ITEM)", "EvidenceRef"],
        "next_entity_types": ["Item"],
    },
    "inspect_machine_load": {
        "label": "查看机器负载",
        "description": "计算 Machine 的当前生产负载与容量对比。",
        "entity_type": "Machine",
        "returns": ["EvidenceRef"],
        "next_entity_types": [],
    },
    "inspect_machine_calendar": {
        "label": "查看机器日历",
        "description": "查询 Machine 的生产时间分布。",
        "entity_type": "Machine",
        "returns": ["EvidenceRef"],
        "next_entity_types": [],
    },
    "inspect_machine_item_switches": {
        "label": "查看机器物料切换",
        "description": "检查 Machine 上生产不同 Item 的切换频率，评估换型成本。",
        "entity_type": "Machine",
        "returns": ["EvidenceRef"],
        "next_entity_types": ["Item"],
    },
    "inspect_machine_tool_switches": {
        "label": "查看机器工装切换",
        "description": "检查 Machine 上使用不同 Tool 的切换频率。",
        "entity_type": "Machine",
        "returns": ["EvidenceRef"],
        "next_entity_types": ["Tool"],
    },

    # Tool actions
    "inspect_tool_usage": {
        "label": "查看工装使用",
        "description": "查询 Tool 在当前 Task 中的使用情况。",
        "entity_type": "Tool",
        "returns": ["EntityRef(Machine)", "EvidenceRef"],
        "next_entity_types": ["Machine"],
    },
    "inspect_tool_availability": {
        "label": "查看工装可用性",
        "description": "查询 Tool 的容量和使用情况对比。",
        "entity_type": "Tool",
        "returns": ["EvidenceRef"],
        "next_entity_types": [],
    },

    # BusinessLog actions
    "inspect_log_detail": {
        "label": "查看日志详情",
        "description": "查询 BusinessLog 的详细日志文本和属性。",
        "entity_type": "BusinessLog",
        "returns": ["EvidenceRef"],
        "next_entity_types": ["Item"],
    },
    "jump_to_mentioned_entities": {
        "label": "跳转到日志提及的实体",
        "description": "从 BusinessLog 通过 MENTIONS_ITEM 找到被提及的 Item。",
        "entity_type": "BusinessLog",
        "returns": ["EntityRef(Item)"],
        "next_entity_types": ["Item"],
    },
}
