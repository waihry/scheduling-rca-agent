# Ontology Design

## Core Entities

| Entity | Node ID Template | Primary Key | Source Table(s) |
|--------|-----------------|-------------|-----------------|
| Task | `task:{task_id}` | task_id | algorithm_task, biz_cost_result |
| Order | `order:{order_code}` | order_code | biz_order |
| Item | `item:{item_code}` | item_code | biz_item, biz_inv |
| Machine | `machine:{machine_code}` | machine_code | biz_machine |
| Tool | `tool:{tool_code}` | tool_code | biz_tool |
| BusinessLog | `business-log:{task_id}:{id}` | id | business_log |

## Core Relations

See `ontology/core_relations.py` for the complete relation type registry with 16 relation types.

## Design Decisions

1. **CostResult is NOT a core entity.** Cost fields are stored as Task node properties.
2. **ProductionResult is NOT a core entity.** Production data is stored as PRODUCES_ITEM edge properties.
3. **DeliveryResult is NOT a core entity.** Delivery data is stored as DELIVERS_ORDER edge properties.
4. **OrderLine is NOT a core entity.** Line-level data is stored as DEMANDS_ITEM edge properties.
