"""Graph 查询封装层。

所有查询通过 Neo4jGraphStore 执行，返回统一的 EntityRef / EdgeRef / EvidenceRef。
"""

from __future__ import annotations

from typing import Any

from . import cypher_templates as tpl
from .evidence_projection import (
    EdgeRef,
    EntityRef,
    EvidenceRef,
    edge_ref,
    entity_ref,
    evidence_ref,
    properties_to_dict,
)
from ..ontology.core_entities import EntityType
from ..ontology.core_relations import RelationType


class GraphQueryExecutor:
    """封装 Neo4j 查询，将结果投影为标准模型。"""

    def __init__(self, graph_store: Any) -> None:
        """graph_store: Neo4jGraphStore 实例（来自 action_service）。"""
        self._store = graph_store

    def _run(self, cypher: str, **params: Any) -> list[dict[str, Any]]:
        with self._store.driver.session() as session:
            return session.run(cypher, **params).data()

    def _run_one(self, cypher: str, **params: Any) -> dict[str, Any] | None:
        rows = self._run(cypher, **params)
        return rows[0] if rows else None

    # ═══════════════════════════════════════════════════════════
    # Task queries
    # ═══════════════════════════════════════════════════════════

    def get_task_cost_profile(self, graph_id: str, task_id: int) -> dict[str, Any] | None:
        row = self._run_one(tpl.TASK_COST_PROFILE, graph_id=graph_id, task_node_id=f"task:{task_id}")
        if not row or not row.get("task_props"):
            return None
        props = row["task_props"]
        costs = {
            "delay_cost": float(props.get("delay_cost") or props.get("cost_delay_cost") or 0),
            "setup_cost": float(props.get("setup_cost") or props.get("cost_setup_cost") or 0),
            "holding_cost": float(props.get("holding_cost") or props.get("cost_holding_cost") or 0),
            "substitution_cost": float(props.get("substitution_cost") or props.get("cost_substitution_cost") or 0),
            "production_cost": float(props.get("production_cost") or props.get("cost_production_cost") or 0),
            "total_cost": float(props.get("total_cost") or props.get("cost_total_cost") or 0),
        }
        ranked = sorted(
            [(k, v) for k, v in costs.items() if k != "total_cost" and v > 0],
            key=lambda x: x[1],
            reverse=True,
        )
        dominant = ranked[0][0] if ranked else None
        return {
            "task_id": task_id,
            "effective_costs": costs,
            "cost_rank": [{"type": k, "value": v} for k, v in ranked],
            "dominant_cost_type": dominant,
            "source": {
                "source_table": props.get("cost_source_table"),
                "source_row_id": props.get("cost_source_row_id"),
            },
        }

    def list_related_orders(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        return self._run(tpl.TASK_RELATED_ORDERS, graph_id=graph_id, task_node_id=f"task:{task_id}")

    def list_delay_cost_orders(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        return self._run(tpl.TASK_DELAY_COST_ORDERS, graph_id=graph_id, task_node_id=f"task:{task_id}")

    def list_late_delivery_orders(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        return self._run(tpl.TASK_LATE_DELIVERY_ORDERS, graph_id=graph_id, task_node_id=f"task:{task_id}")

    def list_uncovered_orders(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        return self._run(tpl.TASK_UNCOVERED_ORDERS, graph_id=graph_id, task_node_id=f"task:{task_id}")

    def list_task_delivery_relations(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        return self._run(tpl.TASK_DELIVERY_RELATIONS, graph_id=graph_id, task_node_id=f"task:{task_id}")

    def list_task_production_relations(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        return self._run(tpl.TASK_PRODUCTION_RELATIONS, graph_id=graph_id, task_node_id=f"task:{task_id}", task_id=task_id)

    def list_task_substitution_relations(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        return self._run(tpl.TASK_SUBSTITUTION_RELATIONS, graph_id=graph_id, task_id=task_id)

    def inspect_task_logs(self, graph_id: str, task_id: int, max_logs: int = 20) -> list[dict[str, Any]]:
        return self._run(tpl.TASK_LOGS, graph_id=graph_id, task_node_id=f"task:{task_id}", max_logs=max_logs)

    def inspect_task_log_mentions(self, graph_id: str, task_id: int) -> list[dict[str, Any]]:
        return self._run(tpl.TASK_LOG_MENTIONS, graph_id=graph_id, task_node_id=f"task:{task_id}")

    # ═══════════════════════════════════════════════════════════
    # Order queries
    # ═══════════════════════════════════════════════════════════

    def inspect_order_demand(self, graph_id: str, order_node_id: str) -> list[dict[str, Any]]:
        return self._run(tpl.ORDER_DEMAND, graph_id=graph_id, order_node_id=order_node_id)

    def inspect_order_deliveries(self, graph_id: str, task_node_id: str, order_node_id: str, order_code: str = "") -> list[dict[str, Any]]:
        return self._run(tpl.ORDER_DELIVERIES, graph_id=graph_id, task_node_id=task_node_id, order_node_id=order_node_id, order_code=order_code)

    def calculate_order_coverage_gap(self, graph_id: str, task_node_id: str, order_node_id: str) -> dict[str, Any] | None:
        return self._run_one(tpl.ORDER_COVERAGE_GAP, graph_id=graph_id, task_node_id=task_node_id, order_node_id=order_node_id)

    # ═══════════════════════════════════════════════════════════
    # Item queries
    # ═══════════════════════════════════════════════════════════

    def inspect_item_inventory(self, graph_id: str, item_node_id: str) -> dict[str, Any] | None:
        return self._run_one(tpl.ITEM_INVENTORY, graph_id=graph_id, item_node_id=item_node_id)

    def inspect_item_bom_materials(self, graph_id: str, item_node_id: str) -> list[dict[str, Any]]:
        return self._run(tpl.ITEM_BOM_MATERIALS, graph_id=graph_id, item_node_id=item_node_id)

    def inspect_item_production(self, graph_id: str, item_node_id: str, task_id: int) -> list[dict[str, Any]]:
        return self._run(tpl.ITEM_PRODUCTION, graph_id=graph_id, item_node_id=item_node_id, task_id=task_id)

    def inspect_item_resources(self, graph_id: str, item_node_id: str) -> dict[str, Any] | None:
        return self._run_one(tpl.ITEM_RESOURCES, graph_id=graph_id, item_node_id=item_node_id)

    def inspect_item_substitutions(self, graph_id: str, item_node_id: str) -> list[dict[str, Any]]:
        return self._run(tpl.ITEM_SUBSTITUTIONS, graph_id=graph_id, item_node_id=item_node_id)

    # ═══════════════════════════════════════════════════════════
    # Machine queries
    # ═══════════════════════════════════════════════════════════

    def inspect_machine_production_sequence(self, graph_id: str, machine_node_id: str, task_id: int) -> list[dict[str, Any]]:
        return self._run(tpl.MACHINE_PRODUCTION_SEQUENCE, graph_id=graph_id, machine_node_id=machine_node_id, task_id=task_id)

    def inspect_machine_load(self, graph_id: str, machine_node_id: str, task_id: int) -> dict[str, Any] | None:
        return self._run_one(tpl.MACHINE_LOAD, graph_id=graph_id, machine_node_id=machine_node_id, task_id=task_id)

    def inspect_machine_item_switches(self, graph_id: str, machine_node_id: str, task_id: int) -> dict[str, Any] | None:
        return self._run_one(tpl.MACHINE_ITEM_SWITCHES, graph_id=graph_id, machine_node_id=machine_node_id, task_id=task_id)

    def inspect_machine_tool_switches(self, graph_id: str, machine_node_id: str, task_id: int) -> dict[str, Any] | None:
        return self._run_one(tpl.MACHINE_TOOL_SWITCHES, graph_id=graph_id, machine_node_id=machine_node_id, task_id=task_id)

    # ═══════════════════════════════════════════════════════════
    # 通用查询
    # ═══════════════════════════════════════════════════════════

    def read_graph_schema_summary(self, graph_id: str) -> dict[str, Any]:
        row = self._run_one(tpl.GRAPH_SCHEMA_SUMMARY, graph_id=graph_id)
        if not row:
            return {"node_types": {}, "relation_types": {}}
        return {
            "node_types": self._counts(row.get("node_types", [])),
            "relation_types": self._counts(row.get("relation_types", [])),
        }

    def node_exists(self, graph_id: str, node_id: str) -> bool:
        row = self._run_one(tpl.NODE_EXISTS, graph_id=graph_id, node_id=node_id)
        return bool(row and row.get("exists"))

    def read_graph(self, graph_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        return self._store.read_graph(graph_id)

    @staticmethod
    def _counts(values: list[Any]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for v in values:
            if v is None:
                continue
            key = str(v)
            counts[key] = counts.get(key, 0) + 1
        return dict(sorted(counts.items()))
