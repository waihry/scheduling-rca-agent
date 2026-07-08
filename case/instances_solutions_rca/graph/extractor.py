"""Extract graph nodes and edges from prebuilt Instances_Solutions indexes."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .indexes import InstanceIndexes, JsonObject


GraphNode = dict[str, Any]
GraphEdge = dict[str, Any]


def extract_graph(indexes: InstanceIndexes, include_inventory_records: bool = False) -> dict[str, Any]:
    """Extract normalized graph data from instance indexes."""
    nodes: list[GraphNode] = []
    edges: list[GraphEdge] = []

    nodes.append(_task_node(indexes))
    nodes.extend(_item_nodes(indexes))
    nodes.extend(_machine_nodes(indexes))
    nodes.extend(_tool_nodes(indexes))
    nodes.extend(_order_nodes(indexes))
    nodes.append(_cost_summary_node(indexes))
    nodes.extend(_schedule_batch_nodes(indexes))
    nodes.extend(_delivery_trace_nodes(indexes))
    nodes.extend(_production_guidance_nodes(indexes))

    if include_inventory_records:
        nodes.extend(_inventory_nodes(indexes))
        nodes.extend(_expired_nodes(indexes))

    edges.extend(_order_edges(indexes))
    edges.extend(_input_constraint_edges(indexes))
    edges.extend(_tool_availability_edges(indexes))
    edges.append(_edge(indexes, indexes.identity.task_id(), indexes.identity.cost_summary_id(), "HAS_COST_SUMMARY"))
    edges.extend(_schedule_batch_edges(indexes))
    edges.extend(_delivery_trace_edges(indexes))
    edges.extend(_production_guidance_edges(indexes))

    if include_inventory_records:
        edges.extend(_inventory_edges(indexes))

    return {
        "graph_id": indexes.identity.graph_id,
        "instance_id": indexes.identity.instance_id,
        "nodes": nodes,
        "edges": edges,
    }


def _task_node(indexes: InstanceIndexes) -> GraphNode:
    output_data = indexes.files.output_data
    input_data = indexes.files.input_data
    return _node(
        indexes,
        indexes.identity.task_id(),
        ["Task"],
        {
            "instance_id": indexes.files.instance_id,
            "period_num": input_data.get("period_num"),
            "success": output_data.get("success"),
            "message": output_data.get("message"),
            "generated_at": output_data.get("generated_at"),
            "version": output_data.get("version"),
            "metadata": output_data.get("metadata"),
            "global_config": output_data.get("global_config"),
            "production_param": input_data.get("production_param"),
        },
    )


def _item_nodes(indexes: InstanceIndexes) -> Iterable[GraphNode]:
    for item_code, item in indexes.items_by_code.items():
        yield _node(indexes, indexes.identity.item_id(item_code), ["Item"], dict(item))


def _machine_nodes(indexes: InstanceIndexes) -> Iterable[GraphNode]:
    for machine_code, machine in indexes.machines_by_code.items():
        props = dict(machine)
        first_shift = (machine.get("shift_list") or [{}])[0] if machine.get("shift_list") else {}
        props.update(
            {
                "machine_code": machine_code,
                "capacity": _cost_value(first_shift.get("capacity")),
                "extra_capacity": _cost_value(first_shift.get("extra_capacity")),
                "shift_cost": _cost_value(first_shift.get("shift_cost")),
                "extra_capacity_cost": _cost_value(first_shift.get("extra_capacity_cost")),
            }
        )
        yield _node(indexes, indexes.identity.machine_id(machine_code), ["Machine"], props)


def _tool_nodes(indexes: InstanceIndexes) -> Iterable[GraphNode]:
    for tool_code, tool in indexes.tools_by_code.items():
        props = dict(tool)
        props["tool_code"] = tool_code
        props["capacity"] = _cost_value(tool.get("capacity"))
        yield _node(indexes, indexes.identity.tool_id(tool_code), ["Tool"], props)


def _order_nodes(indexes: InstanceIndexes) -> Iterable[GraphNode]:
    for order_id, order in indexes.orders_by_id.items():
        yield _node(indexes, indexes.identity.order_id(order_id), ["Order"], dict(order))


def _cost_summary_node(indexes: InstanceIndexes) -> GraphNode:
    return _node(
        indexes,
        indexes.identity.cost_summary_id(),
        ["CostSummary"],
        dict(indexes.files.output_data.get("cost_summary", {})),
    )


def _schedule_batch_nodes(indexes: InstanceIndexes) -> Iterable[GraphNode]:
    for batch in indexes.schedule_batches:
        schedule_id = batch.get("schedule_id")
        if schedule_id is None:
            continue
        yield _node(indexes, indexes.identity.schedule_batch_id(schedule_id), ["ScheduleBatch"], dict(batch))


def _delivery_trace_nodes(indexes: InstanceIndexes) -> Iterable[GraphNode]:
    for trace in indexes.delivery_traces:
        yield _node(
            indexes,
            indexes.identity.delivery_trace_id(trace["trace_index"]),
            ["DeliveryTrace"],
            dict(trace),
        )


def _production_guidance_nodes(indexes: InstanceIndexes) -> Iterable[GraphNode]:
    for order_id, guidance in indexes.production_guidance_by_order_id.items():
        yield _node(
            indexes,
            indexes.identity.production_guidance_id(order_id),
            ["ProductionGuidance"],
            dict(guidance),
        )


def _inventory_nodes(indexes: InstanceIndexes) -> Iterable[GraphNode]:
    for item_key, values in indexes.files.output_data.get("actual_inventory_record", {}).items():
        item_code = f"item_{item_key}"
        yield _node(
            indexes,
            f"{indexes.identity.node_namespace}:inventory:{item_code}",
            ["InventoryRecord"],
            {"item_code": item_code, "period_values": values},
        )


def _expired_nodes(indexes: InstanceIndexes) -> Iterable[GraphNode]:
    for item_key, values in indexes.files.output_data.get("expired_amount_record", {}).items():
        item_code = f"item_{item_key}"
        yield _node(
            indexes,
            f"{indexes.identity.node_namespace}:expired:{item_code}",
            ["ExpiredRecord"],
            {"item_code": item_code, "period_values": values},
        )


def _order_edges(indexes: InstanceIndexes) -> Iterable[GraphEdge]:
    task_id = indexes.identity.task_id()
    for order_id, order in indexes.orders_by_id.items():
        order_node_id = indexes.identity.order_id(order_id)
        item_code = order.get("item_code")
        yield _edge(
            indexes,
            task_id,
            order_node_id,
            "HAS_ORDER",
            {
                "order_id": order_id,
                "due_period": order.get("due_period"),
                "quantity": order.get("quantity"),
            },
        )
        if item_code:
            yield _edge(
                indexes,
                order_node_id,
                indexes.identity.item_id(item_code),
                "DEMANDS_ITEM",
                {
                    "quantity": order.get("quantity"),
                    "due_period": order.get("due_period"),
                },
            )


def _input_constraint_edges(indexes: InstanceIndexes) -> Iterable[GraphEdge]:
    for bom in indexes.files.input_data.get("bom_list", []):
        bom_id = bom.get("bom_id")
        for bom_map in bom.get("bom_map", []):
            source_item = bom_map.get("item_code")
            if not source_item:
                continue
            for predecessor in bom_map.get("predecessor_list", []):
                target_item = predecessor.get("id")
                if not target_item:
                    continue
                yield _edge(
                    indexes,
                    indexes.identity.item_id(source_item),
                    indexes.identity.item_id(target_item),
                    "REQUIRES_MATERIAL",
                    {"quantity": predecessor.get("value"), "bom_id": bom_id},
                )

    for item_code, item in indexes.items_by_code.items():
        for production_time in item.get("production_time", []):
            machine_code = production_time.get("id")
            if machine_code:
                yield _edge(
                    indexes,
                    indexes.identity.item_id(item_code),
                    indexes.identity.machine_id(machine_code),
                    "CAN_RUN_ON",
                    {"production_time": production_time.get("value")},
                )

        for group_index, tool_group in enumerate(item.get("necessary_tools") or []):
            for tool_index, tool_code in enumerate(tool_group or []):
                yield _edge(
                    indexes,
                    indexes.identity.item_id(item_code),
                    indexes.identity.tool_id(tool_code),
                    "REQUIRES_TOOL",
                    {"tool_group_index": group_index, "tool_index": tool_index},
                )


def _tool_availability_edges(indexes: InstanceIndexes) -> Iterable[GraphEdge]:
    for tool_code, tool in indexes.tools_by_code.items():
        for machine_code in tool.get("available_machines", []):
            yield _edge(
                indexes,
                indexes.identity.tool_id(tool_code),
                indexes.identity.machine_id(machine_code),
                "TOOL_AVAILABLE_ON",
            )


def _schedule_batch_edges(indexes: InstanceIndexes) -> Iterable[GraphEdge]:
    task_id = indexes.identity.task_id()
    for batch in indexes.schedule_batches:
        schedule_id = batch.get("schedule_id")
        if schedule_id is None:
            continue
        batch_id = indexes.identity.schedule_batch_id(schedule_id)
        common_props = {"day": batch.get("day"), "position": batch.get("position")}
        yield _edge(indexes, task_id, batch_id, "HAS_SCHEDULE_BATCH", common_props)

        machine_code = batch.get("machine_code")
        if machine_code:
            yield _edge(indexes, batch_id, indexes.identity.machine_id(machine_code), "RUNS_ON", common_props)

        item_code = batch.get("item_code")
        if item_code:
            yield _edge(
                indexes,
                batch_id,
                indexes.identity.item_id(item_code),
                "PRODUCES_ITEM",
                {
                    "amount": batch.get("amount"),
                    "day": batch.get("day"),
                    "position": batch.get("position"),
                    "changeover_flag": batch.get("changeover_flag"),
                    "is_cross_day": batch.get("is_cross_day"),
                },
            )

        for tool_code in batch.get("tool_codes") or []:
            yield _edge(indexes, batch_id, indexes.identity.tool_id(tool_code), "USES_TOOL", common_props)


def _delivery_trace_edges(indexes: InstanceIndexes) -> Iterable[GraphEdge]:
    task_id = indexes.identity.task_id()
    for trace in indexes.delivery_traces:
        trace_id = indexes.identity.delivery_trace_id(trace["trace_index"])
        yield _edge(indexes, task_id, trace_id, "HAS_DELIVERY_TRACE")

        order_id = trace.get("order_id")
        if order_id is not None:
            yield _edge(
                indexes,
                trace_id,
                indexes.identity.order_id(order_id),
                "DELIVERS_ORDER",
                {"quantity": trace.get("quantity"), "delivery_day": trace.get("delivery_day")},
            )

        item_code = trace.get("item_code")
        if item_code:
            yield _edge(
                indexes,
                trace_id,
                indexes.identity.item_id(item_code),
                "DELIVERS_ITEM",
                {"quantity": trace.get("quantity"), "delivery_day": trace.get("delivery_day")},
            )

        batch_id = trace.get("batch_id")
        if batch_id in indexes.schedule_batches_by_id:
            yield _edge(
                indexes,
                trace_id,
                indexes.identity.schedule_batch_id(batch_id),
                "FROM_SCHEDULE_BATCH",
                {"quantity": trace.get("quantity"), "delivery_day": trace.get("delivery_day")},
            )


def _production_guidance_edges(indexes: InstanceIndexes) -> Iterable[GraphEdge]:
    for order_id, guidance in indexes.production_guidance_by_order_id.items():
        yield _edge(
            indexes,
            indexes.identity.order_id(order_id),
            indexes.identity.production_guidance_id(order_id),
            "HAS_PRODUCTION_GUIDANCE",
            {
                "production_start_day": guidance.get("production_start_day"),
                "production_end_day": guidance.get("production_end_day"),
            },
        )


def _inventory_edges(indexes: InstanceIndexes) -> Iterable[GraphEdge]:
    namespace = indexes.identity.node_namespace
    for item_key in indexes.files.output_data.get("actual_inventory_record", {}):
        item_code = f"item_{item_key}"
        yield _edge(
            indexes,
            indexes.identity.item_id(item_code),
            f"{namespace}:inventory:{item_code}",
            "HAS_INVENTORY_RECORD",
        )
    for item_key in indexes.files.output_data.get("expired_amount_record", {}):
        item_code = f"item_{item_key}"
        yield _edge(
            indexes,
            indexes.identity.item_id(item_code),
            f"{namespace}:expired:{item_code}",
            "HAS_EXPIRED_RECORD",
        )


def _node(indexes: InstanceIndexes, node_id: str, labels: list[str], properties: JsonObject) -> GraphNode:
    return {
        "graph_id": indexes.identity.graph_id,
        "node_id": node_id,
        "labels": labels,
        "properties": properties,
    }


def _edge(
    indexes: InstanceIndexes,
    source_id: str,
    target_id: str,
    relation_type: str,
    properties: JsonObject | None = None,
) -> GraphEdge:
    return {
        "graph_id": indexes.identity.graph_id,
        "source_id": source_id,
        "target_id": target_id,
        "type": relation_type,
        "properties": properties or {},
    }


def _cost_value(value: Any) -> Any:
    if isinstance(value, dict) and "value" in value:
        return value.get("value")
    return value
