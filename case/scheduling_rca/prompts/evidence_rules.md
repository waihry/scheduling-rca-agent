# Evidence Rules

## Evidence Strength Hierarchy

1. **Node properties** (strongest) — e.g., Task.delay_cost, Item.inventory_quantity
2. **Edge/relation properties** — e.g., DELIVERS_ORDER.quantity, DEMANDS_ITEM.quantity, HAS_DELAY_COST_FOR.backlog_cost
3. **SQL binding results** — e.g., biz_cost_result rows, biz_order rows
4. **BusinessLog text** (weakest) — logs may reflect past state, not current master data

## Evidence Traceability

- Every piece of evidence has an `evidence_id` and `source_table`/`source_row_id`.
- When citing evidence in the final answer, reference the evidence ID.
- If `source_table` and `source_row_id` are present, they form a direct link back to the source row.

## Missing Evidence

Common missing evidence patterns:
- `HAS_DELAY_COST_FOR` missing → task has delay_cost but no delay cost order mapping
- `DELIVERS_ORDER.is_late` missing → delivery exists but late flag not computed
- `REQUIRES_MATERIAL` missing → item has no BOM data
- `PRODUCES_ITEM` missing → item has no production result in this task
- `CAN_RUN_ON` missing → item has no machine binding in master data
- `biz_cost_result` missing → SQLite has no cost data for this task

## Anomaly → Evidence Mapping

| Anomaly Type | Required Evidence |
|---|---|
| DelayCostPresent | Task.delay_cost > 0 |
| OrderNotCovered | required_quantity > delivered_quantity |
| LateDelivery | DELIVERS_ORDER.is_late = true, delay_days > 0 |
| MaterialShortage | required > inventory + substitute + production |
| ProductionShortage | produced_quantity < required_quantity |
| SetupCostRisk | Frequent item/tool switches on machine |
| HoldingCostRisk | Production date much earlier than delivery date |
| DeliveryMappingIssue | Delivery order_code ≠ original order_code |
| CostMappingMismatch | SQLite total_cost ≠ Neo4j total_cost |
