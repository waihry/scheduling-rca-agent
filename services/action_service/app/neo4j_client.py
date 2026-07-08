from __future__ import annotations

import re
from typing import Any

from neo4j import GraphDatabase

from .schemas import GraphEdge, GraphNode


_RELATION_RE = re.compile(r"[^A-Z0-9_]")
_LABEL_RE = re.compile(r"[^A-Za-z0-9_]")


def _relation_type(name: str) -> str:
    cleaned = _RELATION_RE.sub("_", name.upper())
    return cleaned or "RELATED_TO"


def _node_label(name: str) -> str:
    cleaned = _LABEL_RE.sub("_", name)
    if not cleaned or not cleaned[0].isalpha():
        return "BusinessEntity"
    return cleaned


class Neo4jGraphStore:
    def __init__(self, uri: str, user: str, password: str) -> None:
        self.driver = GraphDatabase.driver(uri, auth=(user, password))

    def close(self) -> None:
        self.driver.close()

    def verify(self) -> None:
        self.driver.verify_connectivity()

    def ensure_schema(self) -> None:
        query = "CREATE CONSTRAINT graph_node_uid IF NOT EXISTS FOR (n:GraphNode) REQUIRE n.uid IS UNIQUE"
        with self.driver.session() as session:
            session.run(query)

    def clear_graph(self, graph_id: str) -> None:
        with self.driver.session() as session:
            session.run("MATCH (n:GraphNode {graph_id: $graph_id}) DETACH DELETE n", graph_id=graph_id)

    def clear_graphs_by_prefix(self, graph_id_prefix: str) -> None:
        with self.driver.session() as session:
            session.run(
                """
                MATCH (n:GraphNode)
                WHERE n.graph_id STARTS WITH $graph_id_prefix
                DETACH DELETE n
                """,
                graph_id_prefix=graph_id_prefix,
            )

    def clear_all_entities(self) -> None:
        with self.driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")

    def write_graph(self, graph_id: str, nodes: list[GraphNode], edges: list[GraphEdge]) -> None:
        self.ensure_schema()
        self.clear_graph(graph_id)
        with self.driver.session() as session:
            nodes_by_label: dict[str, list[dict[str, Any]]] = {}
            for node in nodes:
                label = _node_label(node.type)
                props = self._node_props(graph_id, node)
                nodes_by_label.setdefault(label, []).append({"uid": props["uid"], "props": props})
            for label, rows in nodes_by_label.items():
                for chunk in self._chunks(rows, 500):
                    session.run(
                        f"""
                        UNWIND $rows AS row
                        MERGE (n:GraphNode:{label} {{uid: row.uid}})
                        SET n = row.props
                        """,
                        rows=chunk,
                    )

            edges_by_type: dict[str, list[dict[str, Any]]] = {}
            for edge in edges:
                rel_type = _relation_type(edge.relation)
                props = dict(edge.properties)
                props.setdefault("edge_id", f"{edge.source}|{edge.relation}|{edge.target}|{len(edges_by_type.get(rel_type, []))}")
                props.update({"graph_id": graph_id, "relation": edge.relation})
                edges_by_type.setdefault(rel_type, []).append(
                    {
                        "source": f"{graph_id}|{edge.source}",
                        "target": f"{graph_id}|{edge.target}",
                        "graph_id": graph_id,
                        "props": props,
                    }
                )
            for rel_type, rows in edges_by_type.items():
                for chunk in self._chunks(rows, 500):
                    session.run(
                        f"""
                        UNWIND $rows AS row
                        MATCH (a:GraphNode {{uid: row.source}})
                        MATCH (b:GraphNode {{uid: row.target}})
                        CREATE (a)-[r:{rel_type}]->(b)
                        SET r = row.props
                        """,
                        rows=chunk,
                    )

    @staticmethod
    def _node_props(graph_id: str, node: GraphNode) -> dict[str, Any]:
        props = dict(node.properties)
        props.update(
            {
                "uid": f"{graph_id}|{node.id}",
                "id": node.id,
                "graph_id": graph_id,
                "type": node.type,
                "label": node.label,
            }
        )
        return props

    @staticmethod
    def _chunks(rows: list[dict[str, Any]], size: int):
        for index in range(0, len(rows), size):
            yield rows[index : index + size]

    def read_graph(self, graph_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        with self.driver.session() as session:
            node_rows = session.run(
                """
                MATCH (n:GraphNode {graph_id: $graph_id})
                RETURN properties(n) AS node
                ORDER BY n.type, n.id
                """,
                graph_id=graph_id,
            ).data()
            edge_rows = session.run(
                """
                MATCH (a:GraphNode {graph_id: $graph_id})-[r]->(b:GraphNode {graph_id: $graph_id})
                RETURN a.id AS source, type(r) AS type, r.relation AS relation, b.id AS target, properties(r) AS properties
                ORDER BY source, relation, target
                """,
                graph_id=graph_id,
            ).data()
        return [row["node"] for row in node_rows], edge_rows

    def query_evidence_paths(self, graph_id: str, task_id: int, order_code: str | None) -> list[dict[str, Any]]:
        task_node_id = f"task:{task_id}"
        order_filter = order_code
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (t:GraphNode {id: $task_node_id, graph_id: $graph_id})
                OPTIONAL MATCH (t)-[:EVALUATES_ORDER]->(o:GraphNode)
                WHERE $order_code IS NULL OR o.order_code = $order_code
                OPTIONAL MATCH (o)-[:DEMANDS_ITEM]->(i:GraphNode)
                OPTIONAL MATCH (i)-[:CAN_RUN_ON]->(m:GraphNode)
                OPTIONAL MATCH (:GraphNode)-[p:PRODUCES_ITEM]->(i)
                WHERE p.graph_id = $graph_id AND p.task_id = $task_id
                RETURN
                  properties(t) AS task,
                  [properties(t)] AS costs,
                  [] AS shortages,
                  collect(DISTINCT properties(o)) AS orders,
                  collect(DISTINCT properties(i)) AS items,
                  collect(DISTINCT properties(m)) AS machines,
                  collect(DISTINCT properties(p)) AS productions
                """,
                graph_id=graph_id,
                task_node_id=task_node_id,
                task_id=task_id,
                order_code=order_filter,
            ).data()

    def get_task_cost(self, graph_id: str, task_id: int) -> dict[str, Any] | None:
        with self.driver.session() as session:
            rows = session.run(
                """
                MATCH (t:GraphNode {id: $task_node_id, graph_id: $graph_id})
                RETURN properties(t) AS cost
                LIMIT 1
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
            ).data()
        return rows[0]["cost"] if rows else None

    def read_graph_schema_summary(self, graph_id: str) -> dict[str, Any]:
        with self.driver.session() as session:
            rows = session.run(
                """
                MATCH (n:GraphNode {graph_id: $graph_id})
                WITH collect(n.type) AS node_types
                MATCH (:GraphNode {graph_id: $graph_id})-[r]->(:GraphNode {graph_id: $graph_id})
                RETURN
                  node_types,
                  collect(r.relation) AS relation_types
                """,
                graph_id=graph_id,
            ).data()
        if not rows:
            return {"node_types": {}, "relation_types": {}}
        return {
            "node_types": self._counts(rows[0].get("node_types", [])),
            "relation_types": self._counts(rows[0].get("relation_types", [])),
        }

    def get_task_cost_profile(self, graph_id: str, task_id: int) -> dict[str, Any] | None:
        cost = self.get_task_cost(graph_id, task_id)
        if not cost:
            return None
        effective_costs = {
            "delay_cost": self._number(cost.get("delay_cost"), cost.get("cost_delay_cost")),
            "setup_cost": self._number(cost.get("setup_cost"), cost.get("cost_setup_cost")),
            "holding_cost": self._number(cost.get("holding_cost"), cost.get("cost_holding_cost")),
            "substitution_cost": self._number(cost.get("substitution_cost"), cost.get("cost_substitution_cost")),
            "production_cost": self._number(cost.get("production_cost"), cost.get("cost_production_cost")),
            "total_cost": self._number(cost.get("total_cost"), cost.get("cost_total_cost")),
        }
        ranked = sorted(
            [{"type": key, "value": value} for key, value in effective_costs.items() if key != "total_cost"],
            key=lambda item: float(item["value"] or 0),
            reverse=True,
        )
        dominant = ranked[0]["type"] if ranked and float(ranked[0]["value"] or 0) > 0 else None
        return {
            "task_id": task_id,
            "raw_cost": cost,
            "effective_costs": effective_costs,
            "dominant_cost_type": dominant,
            "source": {
                "source_table": cost.get("cost_source_table"),
                "source_row_id": cost.get("cost_source_row_id"),
            },
            "evidence_ids": [f"task:{task_id}"],
        }

    def compare_task_cost_components(self, graph_id: str, task_id: int) -> dict[str, Any]:
        profile = self.get_task_cost_profile(graph_id, task_id)
        if not profile:
            return {"cost_rank": [], "dominant_cost_type": None}
        costs = profile["effective_costs"]
        total = float(costs.get("total_cost") or sum(float(v or 0) for k, v in costs.items() if k != "total_cost") or 0)
        rank = []
        for key, value in costs.items():
            if key == "total_cost":
                continue
            numeric = float(value or 0)
            rank.append({"type": key, "value": numeric, "ratio": numeric / total if total > 0 else 0})
        rank.sort(key=lambda item: item["value"], reverse=True)
        return {"cost_rank": rank, "dominant_cost_type": profile.get("dominant_cost_type")}

    def find_orders_in_task(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (t:GraphNode {id: $task_node_id, graph_id: $graph_id})-[r]->(o:GraphNode)
                WHERE o.type = 'Order'
                  AND r.relation IN ['EVALUATES_ORDER', 'DELIVERS_ORDER', 'HAS_DELAY_COST_FOR']
                RETURN
                  o.order_code AS order_code,
                  collect(DISTINCT r.relation) AS evidence_relations,
                  collect(DISTINCT r.edge_id) AS evidence_ids,
                  properties(o) AS order_node
                ORDER BY order_code
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
            ).data()

    def find_uncovered_orders(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (:GraphNode {id: $task_node_id, graph_id: $graph_id})-[:EVALUATES_ORDER]->(o:GraphNode)
                CALL {
                  WITH o
                  OPTIONAL MATCH (o)-[demand:DEMANDS_ITEM]->(:GraphNode)
                  RETURN coalesce(sum(demand.quantity), 0) AS required_quantity
                }
                CALL {
                  WITH o
                  OPTIONAL MATCH (:GraphNode {id: $task_node_id, graph_id: $graph_id})-[delivery:DELIVERS_ORDER]->(o)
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
                  'OrderNotCovered' AS cause_type,
                  delivery_edge_ids AS evidence_ids
                ORDER BY shortage_quantity DESC, order_code
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
            ).data()

    def find_late_delivery_orders(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (:GraphNode {id: $task_node_id, graph_id: $graph_id})-[delivery:DELIVERS_ORDER]->(o:GraphNode)
                WHERE coalesce(delivery.is_late, false) = true OR coalesce(delivery.delay_days, 0) > 0
                RETURN
                  o.order_code AS order_code,
                  coalesce(sum(delivery.quantity), 0) AS late_quantity,
                  coalesce(max(delivery.delay_days), 0) AS max_delay_days,
                  collect(DISTINCT delivery.edge_id) AS delivery_edge_ids
                ORDER BY max_delay_days DESC, late_quantity DESC, order_code
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
            ).data()

    def find_shortage_orders(self, graph_id: str, task_id: int, order_code: str | None) -> list[dict[str, Any]]:
        rows = self.find_uncovered_orders(graph_id, task_id)
        if order_code:
            rows = [row for row in rows if row.get("order_code") == order_code]
        return rows

    def find_delay_cost_orders(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        with self.driver.session() as session:
            rows = session.run(
                """
                MATCH (t:GraphNode {id: $task_node_id, graph_id: $graph_id})-[cost:HAS_DELAY_COST_FOR]->(o:GraphNode)
                CALL {
                  WITH o
                  OPTIONAL MATCH (o)-[demand:DEMANDS_ITEM]->(:GraphNode)
                  RETURN coalesce(sum(demand.quantity), 0) AS required_quantity
                }
                CALL {
                  WITH o
                  OPTIONAL MATCH (:GraphNode {id: $task_node_id, graph_id: $graph_id})-[delivery:DELIVERS_ORDER]->(o)
                  RETURN
                    coalesce(sum(delivery.quantity), 0) AS delivered_quantity,
                    coalesce(sum(CASE WHEN delivery.is_late THEN delivery.quantity ELSE 0 END), 0) AS late_quantity,
                    coalesce(max(delivery.delay_days), 0) AS max_delay_days,
                    collect(DISTINCT delivery.edge_id) AS delivery_edge_ids
                }
                WITH
                  t,
                  o,
                  required_quantity,
                  delivered_quantity,
                  late_quantity,
                  max_delay_days,
                  sum(coalesce(cost.calculated_delay_cost, cost.delay_cost, cost.order_delay_cost, 0)) AS explicit_order_delay_cost,
                  count(cost) AS delay_cost_relation_count,
                  sum(coalesce(cost.backlog_cost, 0)) AS backlog_cost,
                  collect(DISTINCT cost.edge_id) AS delay_cost_edge_ids,
                  delivery_edge_ids,
                  required_quantity - delivered_quantity AS shortage_quantity
                WITH
                  o,
                  required_quantity,
                  delivered_quantity,
                  late_quantity,
                  max_delay_days,
                  CASE
                    WHEN explicit_order_delay_cost > 0 THEN explicit_order_delay_cost
                    WHEN delay_cost_relation_count = 1 THEN coalesce(t.delay_cost, t.cost_delay_cost, backlog_cost, 0)
                    ELSE backlog_cost
                  END AS order_delay_cost,
                  backlog_cost,
                  delay_cost_edge_ids,
                  delivery_edge_ids,
                  shortage_quantity
                RETURN
                  o.order_code AS order_code,
                  'DelayCost' AS cause_type,
                  shortage_quantity AS shortage_quantity,
                  late_quantity AS late_quantity,
                  max_delay_days AS max_delay_days,
                  order_delay_cost AS order_delay_cost,
                  backlog_cost AS backlog_cost,
                  required_quantity AS required_quantity,
                  delivered_quantity AS delivered_quantity,
                  {
                    order_code: o.order_code,
                    task_id: $task_id,
                    required_quantity: required_quantity,
                    delivered_quantity: delivered_quantity,
                    shortage_quantity: shortage_quantity,
                    late_quantity: late_quantity,
                    max_delay_days: max_delay_days,
                    order_delay_cost: order_delay_cost,
                    backlog_cost: backlog_cost,
                    delivery_edge_ids: delivery_edge_ids,
                    delay_cost_edge_ids: delay_cost_edge_ids
                  } AS shortage,
                  delivery_edge_ids AS delivery_edge_ids,
                  delay_cost_edge_ids AS delay_cost_edge_ids,
                  properties(o) AS order_node
                ORDER BY order_delay_cost DESC, late_quantity DESC, shortage_quantity DESC, o.order_code
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
                task_id=task_id,
            ).data()
        return rows

    def trace_shortage_items(self, graph_id: str, task_id: int, order_code: str | None) -> list[dict[str, Any]]:
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (:GraphNode {id: $task_node_id, graph_id: $graph_id})-[:EVALUATES_ORDER]->(o:GraphNode)
                WHERE $order_code IS NULL OR o.order_code = $order_code
                OPTIONAL MATCH (o)-[demand:DEMANDS_ITEM]->(i:GraphNode)
                RETURN
                  o.order_code AS order_code,
                  properties(o) AS order_node,
                  collect(DISTINCT properties(i)) AS items,
                  collect(DISTINCT properties(demand)) AS lines
                ORDER BY order_code
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
                order_code=order_code,
            ).data()

    def trace_order_items(
        self,
        graph_id: str,
        task_id: int,
        order_codes: list[str],
        max_items_per_order: int,
    ) -> list[dict[str, Any]]:
        if not order_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (:GraphNode {id: $task_node_id, graph_id: $graph_id})-[:EVALUATES_ORDER]->(o:GraphNode)
                WHERE o.order_code IN $order_codes
                CALL {
                  WITH o
                  OPTIONAL MATCH (o)-[demand:DEMANDS_ITEM]->(i:GraphNode)
                  WHERE i.type = 'Item'
                  WITH demand, i
                  ORDER BY demand.quantity DESC, i.item_code
                  RETURN
                    collect(DISTINCT properties(i))[0..$max_items_per_order] AS items,
                    collect(DISTINCT properties(demand))[0..$max_items_per_order] AS lines
                }
                RETURN
                  o.order_code AS order_code,
                  properties(o) AS order_node,
                  items,
                  lines
                ORDER BY order_code
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
                order_codes=order_codes,
                max_items_per_order=max_items_per_order,
            ).data()

    def inspect_item_supply(self, graph_id: str, task_id: int, item_codes: list[str]) -> list[dict[str, Any]]:
        if not item_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (i:GraphNode {graph_id: $graph_id})
                WHERE i.type = 'Item' AND i.item_code IN $item_codes
                CALL {
                  WITH i
                  OPTIONAL MATCH (:GraphNode {id: $task_node_id, graph_id: $graph_id})-[:EVALUATES_ORDER]->(:GraphNode)-[demand:DEMANDS_ITEM]->(i)
                  RETURN coalesce(sum(demand.quantity), 0) AS global_order_quantity
                }
                CALL {
                  WITH i
                  OPTIONAL MATCH (:GraphNode {graph_id: $graph_id})-[prod:PRODUCES_ITEM]->(i)
                  WHERE prod.task_id = $task_id
                  RETURN coalesce(sum(prod.produced_quantity), 0) AS task_produced_quantity
                }
                RETURN
                  i.item_code AS item_code,
                  coalesce(i.inventory_quantity, 0) AS inventory_quantity,
                  task_produced_quantity AS task_produced_quantity,
                  global_order_quantity AS global_order_quantity,
                  'item:' + i.item_code AS evidence_id
                ORDER BY item_code
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
                task_id=task_id,
                item_codes=item_codes,
            ).data()

    def inspect_order_deliveries(self, graph_id: str, task_id: int, order_codes: list[str]) -> list[dict[str, Any]]:
        if not order_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (:GraphNode {id: $task_node_id, graph_id: $graph_id})-[d:DELIVERS_ORDER]->(o:GraphNode)
                WHERE o.order_code IN $order_codes
                RETURN
                  o.order_code AS order_code,
                  collect(properties(d)) AS deliveries,
                  coalesce(sum(d.quantity), 0) AS delivered_quantity,
                  coalesce(sum(CASE WHEN d.is_late THEN d.quantity ELSE 0 END), 0) AS late_quantity,
                  coalesce(max(d.delay_days), 0) AS max_delay_days
                ORDER BY order_code
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
                order_codes=order_codes,
            ).data()

    def inspect_item_bom_materials(self, graph_id: str, item_codes: list[str]) -> list[dict[str, Any]]:
        if not item_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (i:GraphNode {graph_id: $graph_id})-[r:REQUIRES_MATERIAL]->(m:GraphNode)
                WHERE i.item_code IN $item_codes
                RETURN
                  i.item_code AS item_code,
                  collect({
                    item_code: m.item_code,
                    edge_id: r.edge_id,
                    usage_quantity: r.quantity,
                    relation: properties(r)
                  }) AS materials
                ORDER BY item_code
                """,
                graph_id=graph_id,
                item_codes=item_codes,
            ).data()

    def calculate_bom_material_requirements(
        self,
        graph_id: str,
        task_id: int,
        order_codes: list[str],
    ) -> list[dict[str, Any]]:
        if not order_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (:GraphNode {id: $task_node_id, graph_id: $graph_id})-[:EVALUATES_ORDER]->(o:GraphNode)-[demand:DEMANDS_ITEM]->(finished:GraphNode)
                WHERE o.order_code IN $order_codes
                MATCH (finished)-[bom:REQUIRES_MATERIAL]->(material:GraphNode)
                WITH
                  o,
                  finished,
                  material,
                  demand,
                  bom,
                  coalesce(demand.quantity, 0) AS finished_required_quantity,
                  coalesce(bom.quantity, 0) AS usage_quantity
                RETURN
                  o.order_code AS order_code,
                  finished.item_code AS finished_item_code,
                  material.item_code AS material_item_code,
                  finished_required_quantity AS finished_required_quantity,
                  usage_quantity AS usage_quantity,
                  finished_required_quantity * usage_quantity AS material_required_quantity,
                  bom.edge_id AS bom_edge_id,
                  demand.edge_id AS demand_edge_id
                ORDER BY order_code, finished_item_code, material_required_quantity DESC
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
                order_codes=order_codes,
            ).data()

    def inspect_material_shortage(
        self,
        graph_id: str,
        task_id: int,
        material_requirements: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        if not material_requirements:
            return []
        required_by_item: dict[str, float] = {}
        demand_edges: dict[str, list[str]] = {}
        for row in material_requirements:
            code = row.get("material_item_code")
            if not code:
                continue
            required_by_item[str(code)] = required_by_item.get(str(code), 0.0) + float(row.get("material_required_quantity") or 0)
            edge_id = row.get("bom_edge_id")
            if edge_id:
                demand_edges.setdefault(str(code), []).append(str(edge_id))
        rows = [{"item_code": code, "required_quantity": qty} for code, qty in required_by_item.items()]
        with self.driver.session() as session:
            result = session.run(
                """
                UNWIND $rows AS row
                MATCH (material:GraphNode {graph_id: $graph_id, type: 'Item', item_code: row.item_code})
                CALL {
                  WITH material
                  OPTIONAL MATCH (material)-[sub:CAN_BE_SUBSTITUTED_BY]->(substitute:GraphNode)
                  RETURN coalesce(sum(substitute.inventory_quantity), 0) AS substitute_available_quantity,
                         collect(DISTINCT substitute.item_code) AS substitute_item_codes
                }
                CALL {
                  WITH material
                  OPTIONAL MATCH (:GraphNode {graph_id: $graph_id})-[prod:PRODUCES_ITEM]->(material)
                  WHERE prod.task_id = $task_id
                  RETURN coalesce(sum(prod.produced_quantity), 0) AS task_produced_quantity
                }
                RETURN
                  material.item_code AS material_item_code,
                  row.required_quantity AS required_quantity,
                  coalesce(material.inventory_quantity, 0) AS inventory_quantity,
                  substitute_available_quantity AS substitute_available_quantity,
                  task_produced_quantity AS task_produced_quantity,
                  row.required_quantity - coalesce(material.inventory_quantity, 0) - substitute_available_quantity - task_produced_quantity AS shortage_quantity,
                  substitute_item_codes AS substitute_item_codes,
                  'item:' + material.item_code AS evidence_id
                ORDER BY shortage_quantity DESC, material_item_code
                """,
                graph_id=graph_id,
                task_id=task_id,
                rows=rows,
            ).data()
        for row in result:
            row["is_shortage"] = float(row.get("shortage_quantity") or 0) > 0
            row["requirement_edge_ids"] = demand_edges.get(str(row.get("material_item_code")), [])
        return result

    def inspect_item_inventory(self, graph_id: str, item_codes: list[str]) -> list[dict[str, Any]]:
        if not item_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (i:GraphNode {graph_id: $graph_id, type: 'Item'})
                WHERE i.item_code IN $item_codes
                RETURN
                  i.item_code AS item_code,
                  coalesce(i.inventory_quantity, 0) AS inventory_quantity,
                  i.inventory_rows AS inventory_rows,
                  'item:' + i.item_code AS evidence_id
                ORDER BY item_code
                """,
                graph_id=graph_id,
                item_codes=item_codes,
            ).data()

    def inspect_task_substitution_results(self, graph_id: str, task_id: int, item_codes: list[str]) -> list[dict[str, Any]]:
        if not item_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (i:GraphNode {graph_id: $graph_id})-[r:SUBSTITUTED_BY_IN_TASK]->(s:GraphNode)
                WHERE i.item_code IN $item_codes AND r.task_id = $task_id
                RETURN
                  i.item_code AS original_item_code,
                  s.item_code AS substitute_item_code,
                  r.substitute_quantity AS substitute_quantity,
                  r.shortage_quantity AS shortage_quantity,
                  r.reason AS reason,
                  r.edge_id AS evidence_id,
                  properties(r) AS relation
                ORDER BY original_item_code, substitute_item_code
                """,
                graph_id=graph_id,
                task_id=task_id,
                item_codes=item_codes,
            ).data()

    def inspect_item_substitutions(self, graph_id: str, item_codes: list[str]) -> list[dict[str, Any]]:
        if not item_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (i:GraphNode {graph_id: $graph_id})-[r:CAN_BE_SUBSTITUTED_BY]->(s:GraphNode)
                WHERE i.item_code IN $item_codes
                OPTIONAL MATCH (i)-[task_sub:SUBSTITUTED_BY_IN_TASK]->(s)
                WHERE task_sub.graph_id = $graph_id
                RETURN
                  i.item_code AS item_code,
                  collect({
                    substitute_item_code: s.item_code,
                    relation: properties(r),
                    task_relation: properties(task_sub)
                  }) AS substitutes
                ORDER BY item_code
                """,
                graph_id=graph_id,
                item_codes=item_codes,
            ).data()

    def inspect_item_production(self, graph_id: str, task_id: int, item_codes: list[str]) -> list[dict[str, Any]]:
        if not item_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (m:GraphNode {graph_id: $graph_id})-[p:PRODUCES_ITEM]->(i:GraphNode)
                WHERE i.type = 'Item' AND i.item_code IN $item_codes
                  AND p.task_id = $task_id
                RETURN
                  p.edge_id AS production_id,
                  i.item_code AS item_code,
                  m.machine_code AS machine_code,
                  p.produced_quantity AS produced_quantity,
                  properties(p) AS production
                ORDER BY item_code, machine_code
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
                task_id=task_id,
                item_codes=item_codes,
            ).data()

    def inspect_item_resources(self, graph_id: str, item_codes: list[str]) -> list[dict[str, Any]]:
        if not item_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (i:GraphNode {graph_id: $graph_id})
                WHERE i.type = 'Item' AND i.item_code IN $item_codes
                OPTIONAL MATCH (i)-[:CAN_RUN_ON]->(m:GraphNode)
                OPTIONAL MATCH (i)-[:REQUIRES_TOOL]->(t:GraphNode)
                RETURN
                  i.item_code AS item_code,
                  collect(DISTINCT m.machine_code) AS machines,
                  collect(DISTINCT t.tool_code) AS tools
                ORDER BY item_code
                """,
                graph_id=graph_id,
                item_codes=item_codes,
            ).data()

    def inspect_related_logs(self, graph_id: str, task_id: int, item_codes: list[str]) -> list[dict[str, Any]]:
        if not item_codes:
            return []
        with self.driver.session() as session:
            return session.run(
                """
                MATCH (:GraphNode {id: $task_node_id, graph_id: $graph_id})-[:HAS_LOG]->(log:GraphNode)-[:MENTIONS_ITEM]->(i:GraphNode)
                WHERE i.type = 'Item' AND i.item_code IN $item_codes
                RETURN
                  log.id AS log_id,
                  log.label AS label,
                  log.text AS text,
                  properties(log) AS log
                ORDER BY log_id
                LIMIT 8
                """,
                graph_id=graph_id,
                task_node_id=f"task:{task_id}",
                item_codes=item_codes,
            ).data()

    @staticmethod
    def _counts(values: list[Any]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for value in values:
            if value is None:
                continue
            key = str(value)
            counts[key] = counts.get(key, 0) + 1
        return dict(sorted(counts.items()))

    @staticmethod
    def _number(*values: Any) -> float:
        for value in values:
            if value is None:
                continue
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
        return 0.0
