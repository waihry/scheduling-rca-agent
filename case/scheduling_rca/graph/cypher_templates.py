"""Cypher 查询模板。

所有模板与现有 graph_builder.py 中构建的 Neo4j Schema 严格对齐：
  - 节点标签：GraphNode
  - 节点属性：id, graph_id, type, label, 以及业务属性（item_code, order_code, machine_code 等）
  - 关系属性：edge_id, graph_id, relation, source_table, source_row_id, 以及业务属性
"""

from __future__ import annotations

# ═══════════════════════════════════════════════════════════════
# Task 相关查询
# ═══════════════════════════════════════════════════════════════

TASK_COST_PROFILE = """
MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})
RETURN properties(t) AS task_props
"""

TASK_RELATED_ORDERS = """
MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[r]->(o:GraphNode)
WHERE o.type = 'Order'
  AND r.relation IN ['EVALUATES_ORDER', 'DELIVERS_ORDER', 'HAS_DELAY_COST_FOR']
RETURN
  o.id AS order_id,
  o.order_code AS order_code,
  collect(DISTINCT r.relation) AS relations,
  collect(DISTINCT {edge_id: r.edge_id, relation: r.relation, properties: properties(r)}) AS edges
ORDER BY order_code
"""

TASK_DELAY_COST_ORDERS = """
MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[r:HAS_DELAY_COST_FOR]->(o:GraphNode)
WITH t, o, r, properties(r) AS cost_edge
OPTIONAL MATCH (t)-[d:DELIVERS_ORDER]->(o)
WITH
  t,
  o,
  r,
  cost_edge,
  coalesce(sum(CASE WHEN coalesce(d.is_late, false) THEN coalesce(d.quantity, 0) ELSE 0 END), 0) AS late_quantity,
  coalesce(max(d.delay_days), 0) AS max_delay_days
WITH
  t,
  o,
  r,
  cost_edge,
  late_quantity,
  max_delay_days,
  coalesce(cost_edge.backlog_cost, 0) AS backlog_cost,
  coalesce(
    cost_edge.calculated_delay_cost,
    cost_edge.delay_cost,
    CASE
      WHEN late_quantity > 0 AND max_delay_days > 0 THEN late_quantity * max_delay_days * coalesce(cost_edge.backlog_cost, 0)
      ELSE 0
    END
  ) AS computed_delay_cost
RETURN
  o.id AS order_id,
  o.order_code AS order_code,
  backlog_cost AS backlog_cost,
  late_quantity AS delayed_quantity,
  max_delay_days AS delay_days,
  computed_delay_cost AS calculated_delay_cost,
  r.edge_id AS cost_edge_id,
  cost_edge AS cost_edge
ORDER BY computed_delay_cost DESC
"""

TASK_LATE_DELIVERY_ORDERS = """
MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[d:DELIVERS_ORDER]->(o:GraphNode)
WHERE coalesce(d.is_late, false) = true OR coalesce(d.delay_days, 0) > 0
RETURN
  o.order_code AS order_code,
  coalesce(sum(d.quantity), 0) AS late_quantity,
  coalesce(max(d.delay_days), 0) AS max_delay_days,
  collect(DISTINCT d.edge_id) AS delivery_edge_ids
ORDER BY max_delay_days DESC, late_quantity DESC, order_code
"""

TASK_UNCOVERED_ORDERS = """
MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[:EVALUATES_ORDER]->(o:GraphNode)
CALL {
  WITH o
  OPTIONAL MATCH (o)-[demand:DEMANDS_ITEM]->(:GraphNode)
  RETURN coalesce(sum(demand.quantity), 0) AS required_quantity
}
CALL {
  WITH o
  OPTIONAL MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[delivery:DELIVERS_ORDER]->(o)
  RETURN coalesce(sum(delivery.quantity), 0) AS delivered_quantity,
         collect(DISTINCT delivery.edge_id) AS delivery_edge_ids
}
WITH o, required_quantity, delivered_quantity, delivery_edge_ids,
     required_quantity - delivered_quantity AS shortage_quantity
WHERE shortage_quantity > 0
RETURN
  o.order_code AS order_code,
  required_quantity AS required_quantity,
  delivered_quantity AS delivered_quantity,
  shortage_quantity AS shortage_quantity,
  delivery_edge_ids AS evidence_ids
ORDER BY shortage_quantity DESC, order_code
"""

TASK_DELIVERY_RELATIONS = """
MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[r:DELIVERS_ORDER]->(o:GraphNode)
RETURN
  o.id AS order_id,
  o.order_code AS order_code,
  sum(coalesce(r.quantity, 0)) AS delivered_quantity,
  sum(CASE WHEN coalesce(r.is_late, false) THEN coalesce(r.quantity, 0) ELSE 0 END) AS late_quantity,
  max(coalesce(r.delay_days, 0)) AS max_delay_days,
  collect(r.edge_id) AS evidence_edge_ids,
  collect(properties(r)) AS delivery_edges
"""

TASK_PRODUCTION_RELATIONS = """
MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[:PRODUCES_ON]->(m:GraphNode)
MATCH (m)-[p:PRODUCES_ITEM]->(i:GraphNode)
WHERE p.task_id = $task_id
RETURN
  i.item_code AS item_code,
  m.id AS machine_node_id,
  m.machine_code AS machine_code,
  sum(coalesce(p.produced_quantity, p.amount, 0)) AS produced_quantity,
  collect(properties(p)) AS production_edges
ORDER BY produced_quantity DESC
"""

TASK_SUBSTITUTION_RELATIONS = """
MATCH (i:GraphNode {graph_id: $graph_id})-[r:SUBSTITUTED_BY_IN_TASK]->(s:GraphNode)
WHERE r.task_id = $task_id
RETURN
  i.item_code AS original_item_code,
  s.item_code AS substitute_item_code,
  r.substitute_quantity AS substitute_quantity,
  r.edge_id AS evidence_id,
  properties(r) AS substitution_edge
ORDER BY original_item_code, substitute_item_code
"""

TASK_LOGS = """
MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[:HAS_LOG]->(log:GraphNode)
RETURN
  log.id AS log_id,
  log.type AS log_type,
  log.log AS log_text,
  properties(log) AS log_props
ORDER BY log_id
LIMIT $max_logs
"""

TASK_LOG_MENTIONS = """
MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[:HAS_LOG]->(log:GraphNode)-[:MENTIONS_ITEM]->(i:GraphNode)
RETURN
  log.id AS log_id,
  i.id AS item_id,
  i.item_code AS item_code
ORDER BY log_id
"""

# ═══════════════════════════════════════════════════════════════
# Order 相关查询
# ═══════════════════════════════════════════════════════════════

ORDER_DEMAND = """
MATCH (o:GraphNode {graph_id: $graph_id, id: $order_node_id})-[r:DEMANDS_ITEM]->(i:GraphNode)
RETURN
  o.id AS order_id,
  i.id AS item_id,
  i.item_code AS item_code,
  r.quantity AS required_quantity,
  r.source_table AS source_table,
  r.source_row_id AS source_row_id,
  properties(r) AS edge_properties
ORDER BY r.quantity DESC
"""

ORDER_DELIVERIES = """
MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[d:DELIVERS_ORDER]->(o:GraphNode {graph_id: $graph_id})
WHERE o.id = $order_node_id OR o.order_code = $order_code
RETURN
  o.order_code AS order_code,
  collect(properties(d)) AS deliveries,
  coalesce(sum(d.quantity), 0) AS delivered_quantity,
  coalesce(sum(CASE WHEN d.is_late THEN d.quantity ELSE 0 END), 0) AS late_quantity,
  coalesce(max(d.delay_days), 0) AS max_delay_days
"""

ORDER_COVERAGE_GAP = """
MATCH (o:GraphNode {graph_id: $graph_id, id: $order_node_id})
CALL {
  WITH o
  OPTIONAL MATCH (o)-[demand:DEMANDS_ITEM]->(:GraphNode)
  RETURN coalesce(sum(demand.quantity), 0) AS required_quantity
}
CALL {
  WITH o
  OPTIONAL MATCH (t:GraphNode {graph_id: $graph_id, id: $task_node_id})-[delivery:DELIVERS_ORDER]->(o)
  RETURN coalesce(sum(delivery.quantity), 0) AS delivered_quantity
}
RETURN
  required_quantity AS required_quantity,
  delivered_quantity AS delivered_quantity,
  required_quantity - delivered_quantity AS coverage_gap
"""

# ═══════════════════════════════════════════════════════════════
# Item 相关查询
# ═══════════════════════════════════════════════════════════════

ITEM_INVENTORY = """
MATCH (i:GraphNode {graph_id: $graph_id, id: $item_node_id})
RETURN
  i.item_code AS item_code,
  coalesce(i.inventory_quantity, 0) AS inventory_quantity,
  i.inventory_rows AS inventory_rows
"""

ITEM_BOM_MATERIALS = """
MATCH (finished:GraphNode {graph_id: $graph_id, id: $item_node_id})-[r:REQUIRES_MATERIAL]->(material:GraphNode)
WITH finished, material, r, properties(r) AS bom_edge
RETURN
  finished.item_code AS finished_item,
  material.id AS material_node_id,
  material.item_code AS material_item,
  coalesce(bom_edge.input_quantity, bom_edge.quantity) AS input_quantity,
  bom_edge.output_quantity AS output_quantity,
  bom_edge.quantity AS quantity,
  bom_edge AS bom_edge
"""

ITEM_PRODUCTION = """
MATCH (m:GraphNode {graph_id: $graph_id})-[p:PRODUCES_ITEM]->(i:GraphNode {graph_id: $graph_id})
WHERE i.id = $item_node_id
  AND p.task_id = $task_id
RETURN
  i.item_code AS item_code,
  m.id AS machine_node_id,
  m.machine_code AS machine_code,
  sum(coalesce(p.produced_quantity, p.amount, 0)) AS produced_quantity,
  collect(properties(p)) AS production_edges
ORDER BY produced_quantity DESC
"""

ITEM_RESOURCES = """
MATCH (i:GraphNode {graph_id: $graph_id})
WHERE i.id = $item_node_id
OPTIONAL MATCH (i)-[:CAN_RUN_ON]->(m:GraphNode)
OPTIONAL MATCH (i)-[:REQUIRES_TOOL]->(t:GraphNode)
RETURN
  i.item_code AS item_code,
  collect(DISTINCT m.machine_code) AS machines,
  collect(DISTINCT t.tool_code) AS tools
"""

ITEM_SUBSTITUTIONS = """
MATCH (i:GraphNode {graph_id: $graph_id})-[r:CAN_BE_SUBSTITUTED_BY]->(s:GraphNode)
WHERE i.id = $item_node_id
RETURN
  i.item_code AS item_code,
  s.item_code AS substitute_item_code,
  properties(r) AS substitution_edge
ORDER BY item_code, substitute_item_code
"""

# ═══════════════════════════════════════════════════════════════
# Machine 相关查询
# ═══════════════════════════════════════════════════════════════

MACHINE_PRODUCTION_SEQUENCE = """
MATCH (m:GraphNode {graph_id: $graph_id})-[p:PRODUCES_ITEM]->(i:GraphNode)
WHERE m.id = $machine_node_id
  AND p.task_id = $task_id
RETURN
  m.machine_code AS machine_code,
  i.item_code AS item_code,
  p.produced_quantity AS produced_quantity,
  p.production_day AS production_day,
  p.tool_code AS tool_code,
  properties(p) AS production_edge
ORDER BY p.production_day, p.position
"""

MACHINE_LOAD = """
MATCH (m:GraphNode {graph_id: $graph_id})
WHERE m.id = $machine_node_id
CALL {
  WITH m
  OPTIONAL MATCH (m)-[p:PRODUCES_ITEM]->(:GraphNode)
  WHERE p.task_id = $task_id
  RETURN sum(coalesce(p.produced_quantity, p.amount, 0)) AS total_produced
}
RETURN
  m.machine_code AS machine_code,
  m.capacity AS capacity,
  m.extra_capacity AS extra_capacity,
  total_produced AS total_produced,
  CASE
    WHEN m.capacity > 0 THEN toFloat(total_produced) / toFloat(m.capacity)
    ELSE 0
  END AS load_ratio
"""

MACHINE_ITEM_SWITCHES = """
MATCH (m:GraphNode {graph_id: $graph_id})-[p:PRODUCES_ITEM]->(i:GraphNode)
WHERE m.id = $machine_node_id
  AND p.task_id = $task_id
WITH m, i, p
ORDER BY p.production_day, p.position
WITH m, collect(i.item_code) AS item_sequence
RETURN
  m.machine_code AS machine_code,
  item_sequence,
  size([idx IN range(1, size(item_sequence)-1) WHERE item_sequence[idx] <> item_sequence[idx-1]]) AS item_swap_count
"""

MACHINE_TOOL_SWITCHES = """
MATCH (m:GraphNode {graph_id: $graph_id})-[p:PRODUCES_ITEM]->(:GraphNode)
WHERE m.id = $machine_node_id
  AND p.task_id = $task_id
  AND p.tool_code IS NOT NULL
WITH m, p
ORDER BY p.production_day, p.position
WITH m, collect(p.tool_code) AS tool_sequence
RETURN
  m.machine_code AS machine_code,
  tool_sequence,
  size([idx IN range(1, size(tool_sequence)-1) WHERE tool_sequence[idx] <> tool_sequence[idx-1]]) AS tool_swap_count
"""

# ═══════════════════════════════════════════════════════════════
# 通用查询
# ═══════════════════════════════════════════════════════════════

EDGE_DETAIL = """
MATCH (a:GraphNode {graph_id: $graph_id})-[r]->(b:GraphNode {graph_id: $graph_id})
WHERE r.edge_id IN $edge_ids
RETURN
  a.id AS source,
  type(r) AS relation_type,
  r.relation AS relation,
  b.id AS target,
  r.source_table AS source_table,
  r.source_row_id AS source_row_id,
  properties(r) AS properties
"""

GRAPH_SCHEMA_SUMMARY = """
MATCH (n:GraphNode {graph_id: $graph_id})
WITH collect(n.type) AS node_types
MATCH (:GraphNode {graph_id: $graph_id})-[r]->(:GraphNode {graph_id: $graph_id})
RETURN
  node_types,
  collect(r.relation) AS relation_types
"""

NODE_EXISTS = """
MATCH (n:GraphNode {graph_id: $graph_id, id: $node_id})
RETURN count(n) > 0 AS exists
"""
