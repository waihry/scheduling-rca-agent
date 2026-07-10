from __future__ import annotations

from hashlib import sha1
from datetime import datetime, timezone
import re
from typing import Any

from .config import Settings
from .neo4j_client import Neo4jGraphStore
from .schemas import BuildGraphResponse, EvidencePath, GraphEdge, GraphNode, QueryGraphResponse
from .sqlite_repository import SQLiteRepository


def _hash(value: str) -> str:
    return sha1(value.encode("utf-8")).hexdigest()[:12]


def _source_row_id(row: dict[str, Any]) -> str:
    return str(row.get("id") or _hash(str(sorted(row.items()))))


def _edge_props(source_table: str, row: dict[str, Any], **extra: Any) -> dict[str, Any]:
    props = dict(row)
    props.update(extra)
    props["source_table"] = source_table
    props["source_row_id"] = _source_row_id(row)
    return props


def _parse_shortage_from_text(text: Any) -> dict[str, Any]:
    value = str(text or "")
    parsed: dict[str, Any] = {}
    shortage = re.search(r"仍缺\s*([0-9]+(?:\.[0-9]+)?)", value)
    if shortage:
        parsed["shortage_quantity"] = float(shortage.group(1))
    required = re.search(r"原料需求\s*([0-9]+(?:\.[0-9]+)?)", value)
    if required:
        parsed["required_quantity"] = float(required.group(1))
    inventory = re.search(r"原料库存\s*([0-9]+(?:\.[0-9]+)?)", value)
    if inventory:
        parsed["inventory_quantity"] = float(inventory.group(1))
    substitute_inventory = re.search(r"替代料\s*(item_\d+)\s*库存\s*([0-9]+(?:\.[0-9]+)?)", value)
    if substitute_inventory:
        parsed["substitute_item_code"] = substitute_inventory.group(1)
        parsed["substitute_available_quantity"] = float(substitute_inventory.group(2))
    if parsed:
        parsed["reason"] = value
    return parsed


def _to_epoch_ms(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    try:
        return int(datetime.fromisoformat(text.replace("T", " ")).replace(tzinfo=timezone.utc).timestamp() * 1000)
    except ValueError:
        return None


class GraphAccumulator:
    def __init__(self) -> None:
        self.nodes: dict[str, GraphNode] = {}
        self.edges: dict[str, GraphEdge] = {}

    def node(self, node_id: str, node_type: str, label: str, **properties: Any) -> str:
        existing = self.nodes.get(node_id)
        props = {key: value for key, value in properties.items() if value is not None}
        if existing:
            existing.properties.update(props)
            return node_id
        self.nodes[node_id] = GraphNode(id=node_id, type=node_type, label=label, properties=props)
        return node_id

    def edge(self, source: str, relation: str, target: str, edge_id: str | None = None, **properties: Any) -> None:
        props = {key: value for key, value in properties.items() if value is not None}
        key = edge_id or f"{source}|{relation}|{target}"
        if edge_id:
            props["edge_id"] = edge_id
        self.edges[key] = GraphEdge(
            source=source,
            relation=relation,
            target=target,
            properties=props,
        )


class OrderDelayGraphBuilder:
    def __init__(self, settings: Settings, repo: SQLiteRepository, graph_store: Neo4jGraphStore) -> None:
        self.settings = settings
        self.repo = repo
        self.graph_store = graph_store

    @staticmethod
    def graph_id(task_id: int, order_code: str | None = None) -> str:
        suffix = order_code or "all"
        return f"scheduling-rca:{task_id}:{suffix}"

    def build(self, task_id: int, order_code: str | None = None) -> BuildGraphResponse:
        graph_id = self.graph_id(task_id, None)
        graph = GraphAccumulator()
        task_node = self._add_task_and_cost_as_properties(graph, task_id)
        self._add_all_cost_results(graph)
        scoped_order_codes = self._task_order_codes(task_id)
        order_nodes = self._add_orders_and_demand_relations(graph, task_node, scoped_order_codes)
        item_codes = self._collect_item_codes(graph)
        self._add_bom_relations(graph, item_codes)
        item_codes = self._collect_item_codes(graph)
        self._add_substitution_relations(graph, item_codes)
        item_codes = self._collect_item_codes(graph)
        self._add_items_and_inventory_as_properties(graph, item_codes)
        self._add_resources(graph, item_codes)
        self._add_delivery_relations(graph, task_node, task_id, order_nodes)
        self._add_production_relations(graph, task_node, task_id)
        self._add_task_substitution_relations(graph, task_id)
        self._add_delay_cost_relations(graph, task_node, task_id, order_nodes)
        self._add_logs(graph, task_node, task_id, item_codes)

        nodes = list(graph.nodes.values())
        edges = list(graph.edges.values())
        self.graph_store.clear_all_entities()
        self.graph_store.write_graph(graph_id, nodes, edges)
        return BuildGraphResponse(
            graph_id=graph_id,
            nodes=nodes,
            edges=edges,
            evidence=[],
            summary={
                "task_id": task_id,
                "order_code": None,
                "node_count": len(nodes),
                "edge_count": len(edges),
                "evidence_count": 0,
                "model": "database_fact_graph",
            },
        )

    def _task_order_codes(self, task_id: int) -> set[str]:
        codes = {
            str(row.get("order_code"))
            for row in self.repo.fetch_task_delivery_rows(task_id)
            if row.get("order_code")
        }
        codes.update(
            str(row.get("order_code"))
            for row in self.repo.fetch_delay_cost_rows(task_id)
            if row.get("order_code")
        )
        return codes

    def _add_task_and_cost_as_properties(self, graph: GraphAccumulator, task_id: int) -> str:
        task = self.repo.fetch_task(task_id) or {"task_id": task_id}
        cost = self.repo.fetch_task_cost(task_id) or {}
        if cost:
            task.update({f"cost_{key}" if key in task else key: value for key, value in cost.items()})
            task["cost_source_table"] = "biz_cost_result"
            task["cost_source_row_id"] = str(cost.get("id") or task_id)
        task_node = graph.node(f"task:{task_id}", "Task", f"Task {task_id}", **task)
        return task_node

    def _add_all_cost_results(self, graph: GraphAccumulator) -> None:
        for row in self.repo.fetch_cost_results():
            result_id = str(row.get("id") or _hash(str(row)))
            cost_task_id = str(row.get("task_id"))
            task_node = graph.node(
                f"task:{cost_task_id}",
                "Task",
                f"Task {cost_task_id}",
                task_id=cost_task_id,
            )
            cost_node = graph.node(
                f"cost-result:{result_id}",
                "CostResult",
                f"CostResult {cost_task_id}",
                **row,
            )
            graph.edge(
                task_node,
                "HAS_COST_RESULT",
                cost_node,
                edge_id=f"biz_cost_result:{result_id}",
                **_edge_props("biz_cost_result", row),
            )

    def _add_orders_and_demand_relations(self, graph: GraphAccumulator, task_node: str, scoped_order_codes: set[str]) -> dict[str, str]:
        order_nodes: dict[str, str] = {}
        headers = self.repo.fetch_order_headers()
        for row in headers:
            order_code = str(row["order_code"])
            if scoped_order_codes and order_code not in scoped_order_codes:
                continue
            order_node = graph.node(f"order:{order_code}", "Order", order_code, **row)
            graph.edge(
                task_node,
                "EVALUATES_ORDER",
                order_node,
                edge_id=f"task-order:{task_node}:{order_code}",
                source_table="biz_order",
                order_code=order_code,
            )
            order_nodes[order_code] = order_node

        for row in self.repo.fetch_order_rows():
            order_code = str(row["order_code"])
            if scoped_order_codes and order_code not in scoped_order_codes:
                continue
            item_code = str(row["item_code"])
            order_node = order_nodes.get(order_code) or graph.node(f"order:{order_code}", "Order", order_code, order_code=order_code)
            item_node = graph.node(f"item:{item_code}", "Item", item_code, item_code=item_code)
            graph.edge(
                order_node,
                "DEMANDS_ITEM",
                item_node,
                edge_id=f"biz_order:{_source_row_id(row)}",
                **_edge_props("biz_order", row),
            )
        return order_nodes

    def _collect_item_codes(self, graph: GraphAccumulator) -> set[str]:
        return {
            str(node.properties.get("item_code"))
            for node in graph.nodes.values()
            if node.properties.get("item_code")
        }

    def _add_items_and_inventory_as_properties(self, graph: GraphAccumulator, item_codes: set[str]) -> None:
        inventory = {str(row["item_code"]): row for row in self.repo.fetch_inventory_aggregate()}
        for row in self.repo.fetch_items():
            item_code = str(row["item_code"])
            if item_code in item_codes:
                props = dict(row)
                props.update(inventory.get(item_code, {}))
                if item_code in inventory:
                    props["inventory_source_table"] = "biz_inv"
                graph.node(f"item:{item_code}", "Item", str(row.get("item_name") or item_code), **props)

    def _add_bom_relations(self, graph: GraphAccumulator, item_codes: set[str]) -> None:
        for row in self.repo.fetch_bom_relations():
            output_item_code = str(row.get("output_item_code"))
            input_item_code = str(row.get("input_item_code"))
            if output_item_code not in item_codes:
                continue
            output_node = graph.node(f"item:{output_item_code}", "Item", output_item_code, item_code=output_item_code)
            input_node = graph.node(f"item:{input_item_code}", "Item", input_item_code, item_code=input_item_code)
            graph.edge(
                output_node,
                "REQUIRES_MATERIAL",
                input_node,
                edge_id=f"biz_process_step_input:{_source_row_id(row)}",
                **_edge_props("biz_process_step_input", row),
            )

    def _add_substitution_relations(self, graph: GraphAccumulator, item_codes: set[str]) -> None:
        for row in self.repo.fetch_item_substitutions():
            item_code = str(row.get("item_code"))
            substitute_code = str(row.get("substitution_item_code"))
            if item_code not in item_codes:
                continue
            item_node = graph.node(f"item:{item_code}", "Item", item_code, item_code=item_code)
            substitute_node = graph.node(f"item:{substitute_code}", "Item", substitute_code, item_code=substitute_code)
            graph.edge(
                item_node,
                "CAN_BE_SUBSTITUTED_BY",
                substitute_node,
                edge_id=f"biz_item_substitution:{_source_row_id(row)}",
                **_edge_props("biz_item_substitution", row),
            )

    def _add_delivery_relations(
        self,
        graph: GraphAccumulator,
        task_node: str,
        task_id: int,
        order_nodes: dict[str, str],
    ) -> None:
        for row in self.repo.fetch_task_delivery_rows(task_id):
            delivery_code = str(row.get("order_code"))
            item_code = str(row["item_code"])
            item_node = graph.node(f"item:{item_code}", "Item", item_code, item_code=item_code)
            if delivery_code in order_nodes:
                order_node = order_nodes[delivery_code]
                due_ms = _to_epoch_ms(graph.nodes[order_node].properties.get("last_due_date"))
                delivery_ms = _to_epoch_ms(row.get("delivery_day"))
                delay_days = None
                if due_ms is not None and delivery_ms is not None:
                    delay_days = max(0, int((delivery_ms - due_ms + 86_399_999) // 86_400_000))
                props = _edge_props(
                    "biz_order_delivery_result",
                    row,
                    delivery_order_code=delivery_code,
                    is_late=bool(delay_days and delay_days > 0),
                    delay_days=delay_days,
                )
                graph.edge(
                    task_node,
                    "DELIVERS_ORDER",
                    order_node,
                    edge_id=f"biz_order_delivery_result:task-order:{_source_row_id(row)}",
                    **props,
                )
                graph.edge(
                    order_node,
                    "DELIVERED_ITEM",
                    item_node,
                    edge_id=f"biz_order_delivery_result:order-item:{_source_row_id(row)}",
                    **props,
                )
            graph.edge(
                task_node,
                "DELIVERS_ITEM",
                item_node,
                edge_id=f"biz_order_delivery_result:task-item:{_source_row_id(row)}",
                **_edge_props("biz_order_delivery_result", row, delivery_order_code=delivery_code),
            )

    def _add_production_relations(self, graph: GraphAccumulator, task_node: str, task_id: int) -> None:
        for row in self.repo.fetch_task_production_rows(task_id):
            item_code = str(row.get("item_code"))
            machine_code = str(row.get("machine_code") or "unknown-machine")
            tool_code = str(row.get("tool_code") or "unknown-tool")
            item_node = graph.node(f"item:{item_code}", "Item", item_code, item_code=item_code)
            machine_node = graph.node(f"machine:{machine_code}", "Machine", machine_code, machine_code=machine_code)
            props = _edge_props(
                "biz_machine_production_result",
                row,
                produced_quantity=row.get("amount"),
                production_day=row.get("day"),
            )
            graph.edge(
                task_node,
                "PRODUCES_ON",
                machine_node,
                edge_id=f"biz_machine_production_result:task-machine:{_source_row_id(row)}",
                **props,
            )
            graph.edge(
                machine_node,
                "PRODUCES_ITEM",
                item_node,
                edge_id=f"biz_machine_production_result:machine-item:{_source_row_id(row)}",
                **props,
            )
            if tool_code and tool_code != "unknown-tool":
                tool_node = graph.node(f"tool:{tool_code}", "Tool", tool_code, tool_code=tool_code)
                graph.edge(
                    machine_node,
                    "USES_TOOL_IN_TASK",
                    tool_node,
                    edge_id=f"biz_machine_production_result:machine-tool:{_source_row_id(row)}",
                    **props,
                )

    def _add_resources(self, graph: GraphAccumulator, item_codes: set[str]) -> None:
        for row in self.repo.fetch_machines():
            code = str(row.get("machine_code"))
            graph.node(f"machine:{code}", "Machine", code, **row)
        for row in self.repo.fetch_tools():
            code = str(row.get("tool_code"))
            graph.node(f"tool:{code}", "Tool", code, **row)

        for row in self.repo.fetch_item_machine_relations():
            item_code = str(row.get("item_code"))
            machine_code = str(row.get("machine_code"))
            if item_code not in item_codes:
                continue
            item_node = graph.node(f"item:{item_code}", "Item", item_code, item_code=item_code)
            machine_node = graph.node(f"machine:{machine_code}", "Machine", machine_code, machine_code=machine_code)
            graph.edge(
                item_node,
                "CAN_RUN_ON",
                machine_node,
                edge_id=f"biz_item_machine_relation:{_source_row_id(row)}",
                **_edge_props("biz_item_machine_relation", row, yield_value=row.get("yield")),
            )

        for row in self.repo.fetch_item_tool_relations():
            item_code = str(row.get("item_code"))
            tool_code = str(row.get("tool_code"))
            if item_code not in item_codes:
                continue
            item_node = graph.node(f"item:{item_code}", "Item", item_code, item_code=item_code)
            tool_node = graph.node(f"tool:{tool_code}", "Tool", tool_code, tool_code=tool_code)
            graph.edge(
                item_node,
                "REQUIRES_TOOL",
                tool_node,
                edge_id=f"biz_item_tool_relation:{_source_row_id(row)}",
                **_edge_props("biz_item_tool_relation", row),
            )

    def _add_task_substitution_relations(self, graph: GraphAccumulator, task_id: int) -> None:
        for row in self.repo.fetch_task_substitution_results(task_id):
            item_code = str(row.get("item_code"))
            substitute_code = str(row.get("substitute_item_code"))
            if not item_code or not substitute_code:
                continue
            item_node = graph.node(f"item:{item_code}", "Item", item_code, item_code=item_code)
            substitute_node = graph.node(f"item:{substitute_code}", "Item", substitute_code, item_code=substitute_code)
            graph.edge(
                item_node,
                "SUBSTITUTED_BY_IN_TASK",
                substitute_node,
                edge_id=f"biz_item_substitution_result:{_source_row_id(row)}",
                **_edge_props("biz_item_substitution_result", row, **_parse_shortage_from_text(row.get("remark"))),
            )

    def _add_delay_cost_relations(
        self,
        graph: GraphAccumulator,
        task_node: str,
        task_id: int,
        order_nodes: dict[str, str],
    ) -> None:
        for row in self.repo.fetch_delay_cost_rows(task_id):
            order_code = str(row.get("order_code"))
            order_node = order_nodes.get(order_code)
            if not order_node:
                continue
            graph.edge(
                task_node,
                "HAS_DELAY_COST_FOR",
                order_node,
                edge_id=f"biz_delay_cost:{_source_row_id(row)}",
                **_edge_props("biz_delay_cost", row, task_id=task_id),
            )

    def _add_logs(self, graph: GraphAccumulator, task_node: str, task_id: int, item_codes: set[str]) -> None:
        for row in self.repo.fetch_task_logs(task_id):
            log_id = str(row.get("id") or _hash(str(row)))
            log_text = str(row.get("log") or "")
            log_node = graph.node(f"business-log:{task_id}:{log_id}", "BusinessLog", f"Log {log_id}", **row)
            graph.edge(task_node, "HAS_LOG", log_node)
            for item_code in item_codes:
                if item_code in log_text:
                    graph.edge(log_node, "MENTIONS_ITEM", f"item:{item_code}")

    def query(self, task_id: int, order_code: str | None = None) -> QueryGraphResponse:
        graph_id = self.graph_id(task_id, None)
        nodes, edges = self.graph_store.read_graph(graph_id)
        paths: list[EvidencePath] = []
        cost = self.graph_store.get_task_cost(graph_id, task_id)
        if cost:
            paths.append(
                EvidencePath(
                    path_type="task_to_delay_cost",
                    node_ids=[f"task:{task_id}"],
                    relation_names=[],
                    explanation=f"Task {task_id} has delay_cost {cost.get('delay_cost')}.",
                    facts={"cost": cost},
                )
            )
        return QueryGraphResponse(
            graph_id=graph_id,
            paths=paths,
            nodes=nodes,
            edges=edges,
            summary={
                "task_id": task_id,
                "order_code": None,
                "path_count": len(paths),
                "node_count": len(nodes),
                "edge_count": len(edges),
            },
        )
