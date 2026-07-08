"""Index raw Instances_Solutions JSON into structures used by graph extraction."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any


JsonObject = dict[str, Any]


@dataclass(frozen=True)
class InstanceFiles:
    instance_id: str
    input_path: Path
    output_path: Path
    input_data: JsonObject
    output_data: JsonObject


@dataclass(frozen=True)
class GraphIdentity:
    instance_id: str
    graph_id: str
    node_namespace: str

    def task_id(self) -> str:
        return f"{self.node_namespace}:task:{self.instance_id}"

    def order_id(self, order_id: int) -> str:
        return f"{self.node_namespace}:order:{order_id}"

    def item_id(self, item_code: str) -> str:
        return f"{self.node_namespace}:item:{item_code}"

    def machine_id(self, machine_code: str) -> str:
        return f"{self.node_namespace}:machine:{machine_code}"

    def tool_id(self, tool_code: str) -> str:
        return f"{self.node_namespace}:tool:{tool_code}"

    def schedule_batch_id(self, schedule_id: int | str) -> str:
        return f"{self.node_namespace}:schedule-batch:{schedule_id}"

    def delivery_trace_id(self, trace_index: int) -> str:
        return f"{self.node_namespace}:delivery-trace:{trace_index}"

    def cost_summary_id(self) -> str:
        return f"{self.node_namespace}:cost-summary:{self.instance_id}"

    def production_guidance_id(self, order_id: int) -> str:
        return f"{self.node_namespace}:production-guidance:{order_id}"


@dataclass(frozen=True)
class InstanceIndexes:
    files: InstanceFiles
    identity: GraphIdentity
    items_by_code: dict[str, JsonObject]
    machines_by_code: dict[str, JsonObject]
    tools_by_code: dict[str, JsonObject]
    orders_by_id: dict[int, JsonObject]
    schedule_batches: list[JsonObject]
    schedule_batches_by_id: dict[int | str, JsonObject]
    delivery_traces: list[JsonObject]
    production_guidance_by_order_id: dict[int, JsonObject]
    order_delivery_days: dict[int, int]


def load_instance_files(data_root: Path, instance_id: str) -> InstanceFiles:
    """Load one input/output pair for an Instances_Solutions instance."""
    input_path = data_root / f"input_bp_{instance_id}.json"
    output_path = data_root / f"output_bp_{instance_id}.json"
    if not input_path.exists():
        raise FileNotFoundError(f"Input JSON not found: {input_path}")
    if not output_path.exists():
        raise FileNotFoundError(f"Output JSON not found: {output_path}")

    return InstanceFiles(
        instance_id=instance_id,
        input_path=input_path,
        output_path=output_path,
        input_data=json.loads(input_path.read_text(encoding="utf-8")),
        output_data=json.loads(output_path.read_text(encoding="utf-8")),
    )


def build_indexes(files: InstanceFiles) -> InstanceIndexes:
    """Build alignment indexes across input and output JSON files."""
    identity = GraphIdentity(
        instance_id=files.instance_id,
        graph_id=f"instances-scheduling:{files.instance_id}:all",
        node_namespace=f"isr:{files.instance_id}",
    )

    input_data = files.input_data
    output_data = files.output_data
    order_delivery_days = _normalize_int_key_dict(output_data.get("order_delivery_days", {}))

    items_by_code = {
        item["item_code"]: item
        for item in input_data.get("item_list", [])
        if item.get("item_code") is not None
    }
    machines_by_code = {
        machine["name"]: machine
        for machine in input_data.get("resource_list", [])
        if machine.get("name") is not None
    }
    tools_by_code = {
        tool["id"]: tool
        for tool in input_data.get("aux_tool_list", [])
        if tool.get("id") is not None
    }

    orders_by_id = _build_positive_demand_orders(input_data, order_delivery_days)
    schedule_batches = _build_schedule_batches(output_data)
    schedule_batches_by_id = {
        batch["schedule_id"]: batch
        for batch in schedule_batches
        if batch.get("schedule_id") is not None
    }
    delivery_traces = _build_delivery_traces(output_data)
    production_guidance_by_order_id = _build_production_guidance(output_data)

    return InstanceIndexes(
        files=files,
        identity=identity,
        items_by_code=items_by_code,
        machines_by_code=machines_by_code,
        tools_by_code=tools_by_code,
        orders_by_id=orders_by_id,
        schedule_batches=schedule_batches,
        schedule_batches_by_id=schedule_batches_by_id,
        delivery_traces=delivery_traces,
        production_guidance_by_order_id=production_guidance_by_order_id,
        order_delivery_days=order_delivery_days,
    )


def _build_positive_demand_orders(
    input_data: JsonObject,
    order_delivery_days: dict[int, int],
) -> dict[int, JsonObject]:
    orders_by_id: dict[int, JsonObject] = {}
    next_order_id = 0
    for item_index, item in enumerate(input_data.get("item_list", [])):
        item_code = item.get("item_code")
        for demand_index, demand in enumerate(item.get("demand_list", [])):
            quantity = _as_number(demand.get("quantity"))
            if quantity is None or quantity <= 0:
                continue

            due_period = _as_int(demand.get("end_time"))
            delivery_period = order_delivery_days.get(next_order_id)
            delay_periods = None
            is_late = False
            is_unfulfilled = delivery_period is None
            if delivery_period is not None and due_period is not None:
                delay_periods = max(0, delivery_period - due_period)
                is_late = delay_periods > 0

            orders_by_id[next_order_id] = {
                "order_id": next_order_id,
                "item_code": item_code,
                "item_index": item_index,
                "demand_index": demand_index,
                "quantity": quantity,
                "due_period": due_period,
                "delivery_period": delivery_period,
                "is_late": is_late,
                "delay_periods": delay_periods,
                "is_unfulfilled": is_unfulfilled,
                "allow_backlog": item.get("allow_backlog"),
                "backlog_cost": item.get("backlog_cost"),
                "priority": None,
            }
            next_order_id += 1
    return orders_by_id


def _build_schedule_batches(output_data: JsonObject) -> list[JsonObject]:
    batches: list[JsonObject] = []
    sequence_index = 0
    for day_index, machines in enumerate(output_data.get("days_machines_schedules", [])):
        for machine_position, jobs in enumerate(machines):
            for job_position, job in enumerate(jobs):
                batch = dict(job)
                machine_id = batch.get("machine_id")
                product_id = batch.get("product_id")
                tool_ids = batch.get("mould_id") or []
                if not isinstance(tool_ids, list):
                    tool_ids = [tool_ids]

                batch["sequence_index"] = sequence_index
                batch["day"] = _as_int(batch.get("day"), default=day_index)
                batch["machine_position"] = machine_position
                batch["position"] = _as_int(batch.get("position"), default=job_position)
                batch["machine_code"] = f"machine_{machine_id}" if machine_id is not None else None
                batch["item_code"] = f"item_{product_id}" if product_id is not None else None
                batch["tool_codes"] = [f"tool_{tool_id}" for tool_id in tool_ids if tool_id is not None]
                batches.append(batch)
                sequence_index += 1
    return batches


def _build_delivery_traces(output_data: JsonObject) -> list[JsonObject]:
    traces: list[JsonObject] = []
    for trace_index, row in enumerate(output_data.get("delivery_batch_trace", [])):
        trace = dict(row)
        product_id = trace.get("product_id")
        trace["trace_index"] = trace_index
        trace["item_code"] = f"item_{product_id}" if product_id is not None else None
        trace["order_id"] = _as_int(trace.get("order_id"))
        traces.append(trace)
    return traces


def _build_production_guidance(output_data: JsonObject) -> dict[int, JsonObject]:
    guidance_by_order_id: dict[int, JsonObject] = {}
    for row in output_data.get("demand_production_guidance", []):
        order_id = _as_int(row.get("order_id"))
        if order_id is None:
            continue
        guidance_by_order_id[order_id] = dict(row)
    return guidance_by_order_id


def _normalize_int_key_dict(raw: Any) -> dict[int, int]:
    if not isinstance(raw, dict):
        return {}
    normalized: dict[int, int] = {}
    for key, value in raw.items():
        int_key = _as_int(key)
        int_value = _as_int(value)
        if int_key is not None and int_value is not None:
            normalized[int_key] = int_value
    return normalized


def _as_int(value: Any, default: int | None = None) -> int | None:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_number(value: Any) -> int | float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number.is_integer():
        return int(number)
    return number
