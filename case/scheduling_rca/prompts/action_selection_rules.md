# Action Selection Rules

## Priority Order

When multiple actions are available, follow this priority:

### Task Entity
1. `inspect_cost_profile` — always first, to understand cost structure
2. Based on dominant cost type:
   - delay_cost > 0 → `list_delay_cost_orders` then `list_late_delivery_orders`
   - setup_cost dominant → `list_task_production_relations`
   - substitution_cost > 0 → `list_task_substitution_relations`
3. `list_uncovered_orders` — auxiliary check (not root cause proof)
4. `inspect_task_logs` — for supplementary evidence

### Order Entity
1. `calculate_order_coverage_gap` — quantify the gap
2. `inspect_order_deliveries` — delivery details with late/delay evidence
3. `inspect_order_demand` — what items are demanded
4. `rank_order_items` — which items contribute most to the gap

### Item Entity
1. `inspect_item_inventory` — stock level
2. `inspect_item_production` — was it produced in this task?
3. `inspect_item_bom_materials` — upstream material dependencies
4. `inspect_item_resources` — machine/tool availability
5. `inspect_item_substitutions` — substitution options

### Machine Entity
1. `inspect_machine_load` — capacity utilization
2. `inspect_machine_production_sequence` — what was produced
3. `inspect_machine_item_switches` — changeover analysis

## When to Backtrack

- Current entity has no more unexplored useful actions
- 3 consecutive actions return `no_data`
- Current path leads away from the user's original question
- Agent has spent more than 5 steps on one entity type without finding evidence
