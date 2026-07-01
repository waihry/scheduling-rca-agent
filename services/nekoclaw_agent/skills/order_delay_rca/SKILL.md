---
name: order-delay-rca
description: Build and query the order delay cost RCA knowledge graph.
---

# Order Delay RCA Skill

Use this skill when the user asks why a scheduling task has delay cost, why an order is delayed, or why an order is not covered.

The available tools call the project Action Service. Do not invent database facts and do not write SQL.

For normal root cause questions, use fine-grained KG tools with the state machine:

1. Call `start_order_delay_rca_session` with `question` and `task_id`. Do not ask the user for `order_code` during delay-cost RCA.
2. Call the next expected tool according to the returned state and `next_actions`.
3. Continue until state is `COMPLETED`, `NO_GRAPH`, or `INSUFFICIENT_EVIDENCE`.
4. Use the returned session context, state transitions, observations, and evidence ids to explain the root cause.

The normal tool order is:

`inspect_existing_graph` -> `get_task_delay_cost` -> `find_delay_cost_orders` -> `trace_delay_order_items` -> `inspect_item_supply` -> `inspect_item_production` -> `inspect_item_resources` -> `inspect_related_logs` -> `synthesize_root_cause`.

`analyze_order_delay_question` is only a convenience wrapper for the web demo. Prefer the fine-grained state-machine tools when demonstrating ReAct reasoning.

Only call `build_order_delay_graph` when the user explicitly asks to build/update the graph, or when `query_order_delay_graph` returns no paths/nodes and the user wants the demo graph prepared.

For the demo case, the main anomaly is usually `OrderShortage / OrderNotCovered`, not direct late delivery. Say that explicitly if the graph paths support it.
