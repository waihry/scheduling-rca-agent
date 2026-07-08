"""Synthesis tools for RCA graph/debug output and business-readable reports."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import re
from typing import Any

from ..state.rca_state import SynthesisResult
from ..state.state_store import SESSION_STORE
from ..state.evidence_store import get_all_evidence_ids, get_evidence_summary


@dataclass
class ReportFacts:
    task_id: int | None = None
    question: str = ""
    intent: str | None = None
    entry_type: str = "Unknown"
    entry_id: str = ""

    task_delay_cost: float | None = None
    task_total_cost: float | None = None
    primary_cost_driver: str | None = None

    delay_orders: list[str] = field(default_factory=list)
    order_code: str | None = None
    required_quantity: float | None = None
    delivered_quantity: float | None = None
    coverage_gap: float | None = None
    late_quantity: float | None = None
    delay_days: float | None = None
    backlog_cost: float | None = None
    computed_delay_cost: float | None = None

    key_items: list[dict[str, Any]] = field(default_factory=list)
    material_requirements: list[dict[str, Any]] = field(default_factory=list)
    material_shortages: list[dict[str, Any]] = field(default_factory=list)
    material_shortage_checked: bool = False
    substitution_checked: bool = False
    actual_substitution_missing: bool = False
    machine_sequences: list[str] = field(default_factory=list)
    machine_production_batches: list[dict[str, Any]] = field(default_factory=list)
    business_logs_found: int = 0
    machine_constraints: list[dict[str, Any]] = field(default_factory=list)
    tool_constraints: list[dict[str, Any]] = field(default_factory=list)

    finished_item_code: str | None = None
    scoped_item_codes: list[str] = field(default_factory=list)
    scoped_machine_codes: list[str] = field(default_factory=list)


def _analysis_entry(state) -> tuple[str, str]:
    if state.task_id is not None:
        return "Task", f"task:{state.task_id}"
    if state.current_entity:
        return state.current_entity.type, state.current_entity.id
    return "Unknown", ""


def _safe_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _first_number(*values: Any) -> float | None:
    for value in values:
        number = _safe_float(value)
        if number is not None:
            return number
    return None


def _fmt(value: Any) -> str:
    number = _safe_float(value)
    if number is None:
        return "-"
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _close_enough(left: Any, right: Any) -> bool:
    a = _safe_float(left)
    b = _safe_float(right)
    if a is None or b is None:
        return False
    return abs(a - b) <= max(1e-6, abs(b) * 0.001)


def _extract_material_shortage_from_text(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    if "item_" not in text:
        return None

    material = None
    substitute = None
    required = None
    inventory = None
    substitute_qty = None
    shortage = None
    finished = None
    usage = None

    m = re.search(r"生产\s*(item_\d+).*?需要\s*([0-9]+(?:\.[0-9]+)?)\s*个\s*(item_\d+)", text)
    if m:
        finished = m.group(1)
        usage = _safe_float(m.group(2))
        material = m.group(3)

    m = re.search(r"(?:订单共需|原料需求|需求)\s*([0-9]+(?:\.[0-9]+)?)", text)
    if m:
        required = _safe_float(m.group(1))

    m = re.search(r"主料库存\s*([0-9]+(?:\.[0-9]+)?)", text)
    if not m:
        m = re.search(r"(?<!替代料)库存\s*([0-9]+(?:\.[0-9]+)?)", text)
    if m:
        inventory = _safe_float(m.group(1))

    m = re.search(r"(item_\d+)\s*可由\s*(item_\d+)\s*替代", text)
    if m:
        material = material or m.group(1)
        substitute = m.group(2)

    m = re.search(r"替代料\s*(item_\d+)", text)
    if m:
        substitute = substitute or m.group(1)

    m = re.search(r"替代料库存\s*([0-9]+(?:\.[0-9]+)?)", text)
    if m:
        substitute_qty = _safe_float(m.group(1))

    m = re.search(r"仍缺\s*([0-9]+(?:\.[0-9]+)?)", text)
    if m:
        shortage = _safe_float(m.group(1))

    # Trigger reason format: 主料 item_478 不足：需求 2368.0，库存 959.0；触发替代料 item_483，但替代后仍缺 601.0
    m = re.search(r"主料\s*(item_\d+)\s*不足", text)
    if m:
        material = material or m.group(1)
    m = re.search(r"触发替代料\s*(item_\d+)", text)
    if m:
        substitute = substitute or m.group(1)

    if material is None and substitute is None and shortage is None:
        return None

    return {
        "material_item_code": material,
        "finished_item_code": finished,
        "usage_quantity": usage,
        "required_quantity": required,
        "inventory_quantity": inventory,
        "substitute_item_code": substitute,
        "substitute_available_quantity": substitute_qty,
        "shortage_quantity": shortage,
        "source_text": text,
        "is_shortage": (shortage or 0) > 0,
    }


def _remember_material_shortage(facts: "ReportFacts", shortage: dict[str, Any] | None) -> None:
    if not shortage:
        return
    facts.material_shortage_checked = True

    material_key = shortage.get("material_item_code") or shortage.get("item_code")
    if shortage.get("required_quantity") is not None:
        merged_requirement = False
        for row in facts.material_requirements:
            row_key = row.get("material_item_code") or row.get("item_code")
            if material_key and row_key == material_key:
                for field, value in shortage.items():
                    if row.get(field) in (None, "") and value not in (None, ""):
                        row[field] = value
                merged_requirement = True
                break
        if not merged_requirement:
            facts.material_requirements.append(dict(shortage))

        # A shortage may be parsed from a later substitution/log line. Enrich it
        # with BOM requirement and inventory facts discovered from another line.
        for row in facts.material_shortages:
            row_key = row.get("material_item_code") or row.get("item_code")
            if material_key and row_key == material_key:
                for field, value in shortage.items():
                    if row.get(field) in (None, "") and value not in (None, ""):
                        row[field] = value

    if (shortage.get("shortage_quantity") or 0) > 0:
        for req in facts.material_requirements:
            req_key = req.get("material_item_code") or req.get("item_code")
            if material_key and req_key == material_key:
                for field, value in req.items():
                    if shortage.get(field) in (None, "") and value not in (None, ""):
                        shortage[field] = value
        key = (
            shortage.get("material_item_code"),
            shortage.get("substitute_item_code"),
            shortage.get("shortage_quantity"),
        )
        for row in facts.material_shortages:
            existing_key = (
                row.get("material_item_code"),
                row.get("substitute_item_code"),
                row.get("shortage_quantity"),
            )
            if existing_key == key:
                for field, value in shortage.items():
                    if row.get(field) in (None, "") and value not in (None, ""):
                        row[field] = value
                return
        facts.material_shortages.append(shortage)


def _remember_machine_batch(facts: "ReportFacts", batch: dict[str, Any] | None) -> None:
    if not batch:
        return
    machine = batch.get("machine_code")
    item = batch.get("item_code")
    quantity = _first_number(batch.get("produced_quantity"), batch.get("amount"))
    if not machine or not item or quantity is None:
        return
    normalized = {
        "machine_code": str(machine),
        "item_code": str(item),
        "produced_quantity": quantity,
        "production_day": batch.get("production_day") or batch.get("day") or batch.get("production_day_utc"),
        "tool_code": batch.get("tool_code"),
    }
    key = (
        normalized["machine_code"],
        normalized["item_code"],
        normalized["produced_quantity"],
        normalized.get("production_day"),
    )
    for row in facts.machine_production_batches:
        existing_key = (
            row.get("machine_code"),
            row.get("item_code"),
            row.get("produced_quantity"),
            row.get("production_day"),
        )
        if existing_key == key:
            return
    facts.machine_production_batches.append(normalized)
    if normalized["machine_code"] not in facts.machine_sequences:
        facts.machine_sequences.append(normalized["machine_code"])


def _remember_resource_constraints_from_text(facts: "ReportFacts", text: str) -> None:
    if not text:
        return
    machines = _unique_re_matches(r"machine_\d+", text)
    tools = _unique_re_matches(r"tool_\d+", text)
    if machines and _contains_any(text, ["队列", "靠后", "排队", "延后", "晚产", "late", "queue", "sequence"]):
        for machine in machines:
            _remember_constraint(
                facts.machine_constraints,
                {
                    "machine_code": machine,
                    "constraint_type": "production_sequence_or_queue",
                    "source_text": text,
                },
                ("machine_code", "constraint_type"),
            )
            _append_unique(facts.machine_sequences, machine)
    if machines and _contains_any(text, ["负载", "产能", "capacity", "load"]):
        for machine in machines:
            _remember_constraint(
                facts.machine_constraints,
                {
                    "machine_code": machine,
                    "constraint_type": "machine_load_or_capacity",
                    "source_text": text,
                },
                ("machine_code", "constraint_type"),
            )
            _append_unique(facts.machine_sequences, machine)
    if tools and _contains_any(text, ["切换", "工装", "tool", "switch"]):
        for machine in machines or [None]:
            _remember_constraint(
                facts.tool_constraints,
                {
                    "machine_code": machine,
                    "tool_codes": tools,
                    "constraint_type": "tool_switch",
                    "source_text": text,
                },
                ("machine_code", "constraint_type", "tool_codes"),
            )
            if machine:
                _append_unique(facts.machine_sequences, machine)


def _remember_constraint(target: list[dict[str, Any]], row: dict[str, Any], key_fields: tuple[str, ...]) -> None:
    def key(value: dict[str, Any]) -> tuple[str, ...]:
        parts: list[str] = []
        for field in key_fields:
            item = value.get(field)
            if isinstance(item, list):
                parts.append(",".join(str(v) for v in item))
            else:
                parts.append(str(item))
        return tuple(parts)

    row_key = key(row)
    for existing in target:
        if key(existing) == row_key:
            return
    target.append(row)


def _merge_machine_constraints(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for row in rows:
        machine = str(row.get("machine_code") or "").strip()
        if not machine:
            continue
        if machine not in merged:
            merged[machine] = {
                "machine_code": machine,
                "constraint_types": [],
                "constraint_type": "",
                "source_texts": [],
            }
            order.append(machine)
        target = merged[machine]
        constraint_type = str(row.get("constraint_type") or "").strip()
        if constraint_type:
            _append_unique(target["constraint_types"], constraint_type)
        source_text = str(row.get("source_text") or "").strip()
        if source_text:
            _append_unique(target["source_texts"], source_text)
        for numeric_key in ("load_ratio", "item_swap_count"):
            value = row.get(numeric_key)
            if value is None:
                continue
            current = target.get(numeric_key)
            try:
                target[numeric_key] = max(float(current), float(value)) if current is not None else value
            except (TypeError, ValueError):
                target[numeric_key] = current if current is not None else value
    result: list[dict[str, Any]] = []
    for machine in order:
        row = merged[machine]
        row["constraint_type"] = " / ".join(row["constraint_types"]) or "machine_constraint"
        result.append(row)
    return result


def _merge_tool_constraints(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for row in rows:
        machine = str(row.get("machine_code") or "").strip() or "related_machine"
        if machine not in merged:
            merged[machine] = {
                "machine_code": None if machine == "related_machine" else machine,
                "tool_codes": [],
                "constraint_types": [],
                "constraint_type": "",
                "source_texts": [],
            }
            order.append(machine)
        target = merged[machine]
        for tool in row.get("tool_codes") or []:
            _append_unique(target["tool_codes"], str(tool))
        constraint_type = str(row.get("constraint_type") or "").strip()
        if constraint_type:
            _append_unique(target["constraint_types"], constraint_type)
        source_text = str(row.get("source_text") or "").strip()
        if source_text:
            _append_unique(target["source_texts"], source_text)
        value = row.get("tool_swap_count")
        if value is not None:
            current = target.get("tool_swap_count")
            try:
                target["tool_swap_count"] = max(float(current), float(value)) if current is not None else value
            except (TypeError, ValueError):
                target["tool_swap_count"] = current if current is not None else value
    result: list[dict[str, Any]] = []
    for machine in order:
        row = merged[machine]
        row["constraint_type"] = " / ".join(row["constraint_types"]) or "tool_constraint"
        result.append(row)
    return result


def _unique_re_matches(pattern: str, text: str) -> list[str]:
    result: list[str] = []
    for match in re.findall(pattern, text):
        if match not in result:
            result.append(match)
    return result


def _contains_any(text: str, tokens: list[str]) -> bool:
    lower = text.lower()
    return any(token.lower() in lower for token in tokens)


def _extract_machine_batches_from_text(text: str) -> list[dict[str, Any]]:
    if not text or "machine_" not in text:
        return []
    machine_match = re.search(r"(machine_\d+)", text)
    item_match = re.search(r"(item_\d+)", text)
    if not machine_match:
        return []
    machine_code = machine_match.group(1)
    item_code = item_match.group(1) if item_match else None
    batches: list[dict[str, Any]] = []

    on_time = re.search(r"到期日\s*([0-9]+(?:\.[0-9]+)?)\s*件", text)
    if on_time:
        batches.append({
            "machine_code": machine_code,
            "item_code": item_code,
            "produced_quantity": _safe_float(on_time.group(1)),
            "production_day": "到期日",
            "batch_type": "on_time",
        })

    delayed = re.search(r"延期日\s*([0-9]+(?:\.[0-9]+)?)\s*件", text)
    if delayed:
        batches.append({
            "machine_code": machine_code,
            "item_code": item_code,
            "produced_quantity": _safe_float(delayed.group(1)),
            "production_day": "延期日",
            "batch_type": "delayed",
        })

    if not batches:
        produced = re.search(r"(?:产出|生产)\s*([0-9]+(?:\.[0-9]+)?)\s*件", text)
        if produced:
            batches.append({
                "machine_code": machine_code,
                "item_code": item_code,
                "produced_quantity": _safe_float(produced.group(1)),
                "production_day": None,
                "batch_type": "total",
            })
    return batches


def _entity_code(entity: Any) -> str | None:
    if not entity:
        return None
    key = getattr(entity, "key", {}) or {}
    for name in ("order_code", "item_code", "machine_code", "tool_code"):
        value = key.get(name)
        if value:
            return str(value)
    label = getattr(entity, "label", None)
    return str(label) if label else getattr(entity, "id", None)


def _append_unique(values: list[str], value: Any) -> None:
    if value in (None, "", []):
        return
    text = str(value)
    if text not in values:
        values.append(text)


def _code_from_node_id(node_id: Any, prefix: str) -> str | None:
    if not node_id:
        return None
    text = str(node_id)
    marker = f"{prefix}:"
    if text.startswith(marker):
        return text[len(marker):]
    return None


def _item_code_from_entity(entity: Any) -> str | None:
    if not entity:
        return None
    key = getattr(entity, "key", {}) or {}
    if key.get("item_code"):
        return str(key["item_code"])
    return _code_from_node_id(getattr(entity, "id", None), "item")


def _machine_code_from_entity(entity: Any) -> str | None:
    if not entity:
        return None
    key = getattr(entity, "key", {}) or {}
    if key.get("machine_code"):
        return str(key["machine_code"])
    return _code_from_node_id(getattr(entity, "id", None), "machine")


def _step_item_codes(step: Any) -> set[str]:
    result: set[str] = set()
    for entity in (getattr(step, "entity_before", None), getattr(step, "entity_after", None)):
        code = _item_code_from_entity(entity)
        if code:
            result.add(code)
    observation = str(getattr(step, "observation", "") or "")
    result.update(re.findall(r"item_\d+", observation))
    return result


def _edge_relation(edge: Any) -> str:
    return str(getattr(edge, "relation", "") or "")


def _scope_report_facts(state: Any, facts: "ReportFacts") -> None:
    """Keep report facts on the current delayed order chain.

    A task can contain many unrelated items and machine batches. The final RCA
    should only summarize items reached from the active delayed order, plus its
    BOM/substitution/resource neighborhood.
    """

    finished_codes: list[str] = []
    scoped_items: list[str] = []
    scoped_machines: list[str] = []

    order_node_ids: set[str] = set()
    for entity in getattr(state, "visited_entities", {}).values():
        if getattr(entity, "type", None) != "Order":
            continue
        code = entity.key.get("order_code") if getattr(entity, "key", None) else None
        if facts.order_code and code == facts.order_code:
            order_node_ids.add(entity.id)
        elif not facts.order_code:
            order_node_ids.add(entity.id)

    for edge in getattr(state, "visited_edges", {}).values():
        relation = _edge_relation(edge)
        if relation in {"DEMANDS_ITEM", "DELIVERED_ITEM"} and (not order_node_ids or edge.source in order_node_ids):
            item_code = _code_from_node_id(edge.target, "item")
            if item_code:
                _append_unique(finished_codes, item_code)
                _append_unique(scoped_items, item_code)

    if not finished_codes:
        for item in facts.key_items:
            item_code = item.get("item_code")
            if item_code and item.get("required_quantity") is not None:
                _append_unique(finished_codes, item_code)
                _append_unique(scoped_items, item_code)
                break

    for req in facts.material_requirements:
        finished = req.get("finished_item_code") or req.get("output_item_code")
        material = req.get("material_item_code") or req.get("input_item_code") or req.get("item_code")
        if not finished_codes or finished in finished_codes:
            _append_unique(scoped_items, finished)
            _append_unique(scoped_items, material)

    for shortage in facts.material_shortages:
        finished = shortage.get("finished_item_code")
        material = shortage.get("material_item_code") or shortage.get("item_code")
        substitute = shortage.get("substitute_item_code")
        if not finished_codes or finished in finished_codes or material in scoped_items:
            _append_unique(scoped_items, finished)
            _append_unique(scoped_items, material)
            _append_unique(scoped_items, substitute)

    for edge in getattr(state, "visited_edges", {}).values():
        relation = _edge_relation(edge)
        source_item = _code_from_node_id(edge.source, "item")
        target_item = _code_from_node_id(edge.target, "item")
        source_machine = _code_from_node_id(edge.source, "machine")
        target_machine = _code_from_node_id(edge.target, "machine")
        if relation in {"REQUIRES_MATERIAL", "CAN_BE_SUBSTITUTED_BY", "SUBSTITUTED_BY_IN_TASK"} and source_item in scoped_items:
            _append_unique(scoped_items, target_item)
        if relation == "CAN_RUN_ON" and source_item in scoped_items:
            _append_unique(scoped_machines, target_machine)
        if relation == "PRODUCES_ITEM" and target_item in scoped_items:
            _append_unique(scoped_machines, source_machine)

    for batch in facts.machine_production_batches:
        if batch.get("item_code") in scoped_items:
            _append_unique(scoped_machines, batch.get("machine_code"))

    if not scoped_items:
        return

    facts.finished_item_code = finished_codes[0] if finished_codes else scoped_items[0]
    facts.scoped_item_codes = scoped_items
    facts.scoped_machine_codes = scoped_machines

    facts.key_items = [
        item for item in facts.key_items
        if item.get("item_code") in scoped_items
    ]
    facts.material_requirements = [
        req for req in facts.material_requirements
        if (
            (req.get("finished_item_code") in finished_codes)
            or (req.get("material_item_code") in scoped_items)
            or (req.get("input_item_code") in scoped_items)
        )
    ]
    facts.material_shortages = [
        row for row in facts.material_shortages
        if (
            (row.get("finished_item_code") in finished_codes)
            or ((row.get("material_item_code") or row.get("item_code")) in scoped_items)
        )
    ]
    facts.machine_production_batches = [
        row for row in facts.machine_production_batches
        if row.get("item_code") in scoped_items
    ]
    if scoped_machines:
        facts.machine_sequences = [code for code in facts.machine_sequences if code in scoped_machines]
        facts.machine_constraints = [
            row for row in facts.machine_constraints
            if row.get("machine_code") in scoped_machines
        ]
        facts.tool_constraints = [
            row for row in facts.tool_constraints
            if row.get("machine_code") in scoped_machines or not row.get("machine_code")
        ]


def _step_entity_id(step: Any) -> str:
    entity = getattr(step, "entity_after", None) or getattr(step, "entity_before", None)
    return getattr(entity, "id", "") if entity else ""


def _step_key(step: Any) -> str:
    args = getattr(step, "arguments", None) or {}
    try:
        arg_key = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
    except TypeError:
        arg_key = str(args)
    return f"{_step_entity_id(step)}|{getattr(step, 'action_name', '')}|{arg_key}"


def _is_debug_step(step: Any) -> bool:
    observation = str(getattr(step, "observation", "") or "")
    status = str(getattr(step, "status", "") or "")
    if status in {"error", "rejected"}:
        return True
    debug_markers = [
        "Action has already been executed",
        "unknown sql binding",
        "Traceback",
        "provider http",
    ]
    return any(marker in observation for marker in debug_markers)


def _business_steps(state) -> list[Any]:
    seen: set[str] = set()
    result = []
    for step in state.reasoning_trace:
        if _is_debug_step(step):
            continue
        key = _step_key(step)
        if key in seen:
            continue
        seen.add(key)
        result.append(step)
    return result


def _stage_for_action(action_name: str) -> str:
    if action_name in {"inspect_cost_profile", "diagnose_cost_mapping"}:
        return "cost"
    if action_name in {"list_delay_cost_orders", "list_related_orders", "list_late_delivery_orders"}:
        return "order"
    if action_name in {"inspect_order_deliveries", "inspect_order_demand", "calculate_order_coverage_gap"}:
        return "delivery"
    if action_name in {"inspect_order_delay_cost"}:
        return "cost_calculation"
    if action_name.startswith("inspect_item"):
        return "item"
    if "bom" in action_name:
        return "bom"
    if "substitution" in action_name:
        return "substitution"
    if "machine" in action_name:
        return "machine"
    if "log" in action_name:
        return "log"
    return "debug"


def _annotate_step(step: Any) -> dict[str, Any]:
    action = getattr(step, "action_name", "")
    stage = _stage_for_action(action)
    observation = str(getattr(step, "observation", "") or "")
    finding = observation[:300]
    implication = ""
    decision_reason = ""
    is_key = False

    if action == "inspect_cost_profile":
        decision_reason = "问题涉及延期成本，先确认 Task 层成本结构。"
        implication = "如果 delay_cost 为正，说明需要继续定位产生延期成本的订单。"
        is_key = True
    elif action == "list_delay_cost_orders":
        decision_reason = "Task 层存在延期成本后，需要定位具体受影响订单。"
        implication = "找到延期成本订单后，RCA 可以从 Task 下钻到 Order。"
        is_key = True
    elif action == "inspect_order_deliveries":
        decision_reason = "定位订单后，需要判断是总量未覆盖还是部分晚交。"
        implication = "晚交量和延期天数是计算延期成本的关键证据。"
        is_key = True
    elif action == "calculate_order_coverage_gap":
        decision_reason = "检查订单需求是否被交付覆盖，用于排除总量缺口。"
        implication = "覆盖缺口为 0 时，问题重点应转向交付时点。"
        is_key = True
    elif action == "inspect_order_delay_cost":
        decision_reason = "需要验证延期数量、延期天数、延期单价是否能闭合成本。"
        implication = "如果计算成本与 Task delay_cost 对齐，直接成本链路闭合。"
        is_key = True
    elif stage in {"bom", "substitution", "machine", "item", "log"}:
        decision_reason = "直接延期链路确认后，继续排查生产、物料、BOM、替代或日志证据。"
        implication = "这些证据用于判断深层原因是否成立。"

    return {
        "step_id": getattr(step, "step_id", None),
        "action_name": action,
        "business_stage": stage,
        "decision_reason": decision_reason,
        "finding": finding,
        "implication": implication,
        "is_key_evidence": is_key,
        "is_debug_only": _is_debug_step(step),
    }


def _extract_report_facts(state) -> ReportFacts:
    entry_type, entry_id = _analysis_entry(state)
    facts = ReportFacts(
        task_id=state.task_id,
        question=state.question,
        intent=state.question_intent,
        entry_type=entry_type,
        entry_id=entry_id,
        delay_orders=list(getattr(state, "active_order_codes", []) or []),
    )

    for entity in state.visited_entities.values():
        summary = entity.summary or {}
        if entity.type == "Task":
            facts.task_delay_cost = _first_number(facts.task_delay_cost, summary.get("delay_cost"))
            facts.task_total_cost = _first_number(facts.task_total_cost, summary.get("total_cost"))
        elif entity.type == "Order":
            code = entity.key.get("order_code") or _entity_code(entity)
            if code and code not in facts.delay_orders:
                facts.delay_orders.append(str(code))
            facts.order_code = facts.order_code or (str(code) if code else None)
            facts.required_quantity = _first_number(facts.required_quantity, summary.get("required_quantity"))
            facts.delivered_quantity = _first_number(facts.delivered_quantity, summary.get("delivered_quantity"))
            facts.coverage_gap = _first_number(facts.coverage_gap, summary.get("coverage_gap"))
            facts.late_quantity = _first_number(facts.late_quantity, summary.get("late_quantity"), summary.get("delayed_quantity"))
            facts.delay_days = _first_number(facts.delay_days, summary.get("delay_days"), summary.get("max_delay_days"))
            facts.backlog_cost = _first_number(facts.backlog_cost, summary.get("backlog_cost"))
            facts.computed_delay_cost = _first_number(
                facts.computed_delay_cost,
                summary.get("computed_delay_cost"),
                summary.get("delay_cost"),
            )
        elif entity.type == "Item":
            item_code = entity.key.get("item_code") or _entity_code(entity)
            if item_code:
                item_fact = {"item_code": item_code, **summary}
                if item_fact not in facts.key_items:
                    facts.key_items.append(item_fact)
        elif entity.type == "Machine":
            machine_code = entity.key.get("machine_code") or _entity_code(entity)
            if machine_code and machine_code not in facts.machine_sequences:
                facts.machine_sequences.append(str(machine_code))
            if machine_code and summary.get("load_ratio") is not None:
                _remember_constraint(
                    facts.machine_constraints,
                    {
                        "machine_code": str(machine_code),
                        "constraint_type": "machine_load_or_capacity",
                        "load_ratio": summary.get("load_ratio"),
                    },
                    ("machine_code", "constraint_type"),
                )
            if machine_code and summary.get("item_swap_count") is not None:
                _remember_constraint(
                    facts.machine_constraints,
                    {
                        "machine_code": str(machine_code),
                        "constraint_type": "item_switch",
                        "item_swap_count": summary.get("item_swap_count"),
                    },
                    ("machine_code", "constraint_type"),
                )
            if machine_code and summary.get("tool_swap_count") is not None:
                _remember_constraint(
                    facts.tool_constraints,
                    {
                        "machine_code": str(machine_code),
                        "constraint_type": "tool_switch",
                        "tool_swap_count": summary.get("tool_swap_count"),
                    },
                    ("machine_code", "constraint_type"),
                )

    for evidence in state.evidence.values():
        ev_facts = evidence.facts or {}
        for text_key in ("log_text", "log", "trigger_reason", "remark", "reason", "source_text"):
            text_value = ev_facts.get(text_key)
            if isinstance(text_value, str):
                _remember_material_shortage(facts, _extract_material_shortage_from_text(text_value))
                _remember_resource_constraints_from_text(facts, text_value)
                for batch in _extract_machine_batches_from_text(text_value):
                    _remember_machine_batch(facts, batch)
        if "delay_cost" in ev_facts:
            facts.task_delay_cost = _first_number(facts.task_delay_cost, ev_facts.get("delay_cost"))
        if "total_cost" in ev_facts:
            facts.task_total_cost = _first_number(facts.task_total_cost, ev_facts.get("total_cost"))
        if ev_facts.get("order_code"):
            order_code = str(ev_facts["order_code"])
            facts.order_code = facts.order_code or order_code
            if order_code not in facts.delay_orders:
                facts.delay_orders.append(order_code)
        facts.required_quantity = _first_number(facts.required_quantity, ev_facts.get("required_quantity"))
        facts.delivered_quantity = _first_number(facts.delivered_quantity, ev_facts.get("delivered_quantity"))
        facts.coverage_gap = _first_number(facts.coverage_gap, ev_facts.get("coverage_gap"), ev_facts.get("shortage_quantity"))
        facts.late_quantity = _first_number(facts.late_quantity, ev_facts.get("late_quantity"), ev_facts.get("delayed_quantity"))
        facts.delay_days = _first_number(facts.delay_days, ev_facts.get("delay_days"), ev_facts.get("max_delay_days"))
        facts.backlog_cost = _first_number(facts.backlog_cost, ev_facts.get("backlog_cost"))
        facts.computed_delay_cost = _first_number(facts.computed_delay_cost, ev_facts.get("computed_delay_cost"))
        _remember_machine_batch(facts, ev_facts)
        if ev_facts.get("machine_code") and (
            ev_facts.get("load_ratio") is not None or ev_facts.get("item_swap_count") is not None
        ):
            _remember_constraint(
                facts.machine_constraints,
                {
                    "machine_code": str(ev_facts.get("machine_code")),
                    "constraint_type": "item_switch" if ev_facts.get("item_swap_count") is not None else "machine_load_or_capacity",
                    "load_ratio": ev_facts.get("load_ratio"),
                    "item_swap_count": ev_facts.get("item_swap_count"),
                },
                ("machine_code", "constraint_type"),
            )
        if ev_facts.get("machine_code") and ev_facts.get("tool_swap_count") is not None:
            _remember_constraint(
                facts.tool_constraints,
                {
                    "machine_code": str(ev_facts.get("machine_code")),
                    "constraint_type": "tool_switch",
                    "tool_swap_count": ev_facts.get("tool_swap_count"),
                    "tool_codes": _unique_re_matches(r"tool_\d+", str(ev_facts.get("tool_sequence") or "")),
                },
                ("machine_code", "constraint_type", "tool_codes"),
            )

        if ev_facts.get("material_item_code"):
            material = dict(ev_facts)
            _remember_material_shortage(facts, material)
            if "shortage_quantity" in ev_facts or "is_shortage" in ev_facts:
                facts.material_shortage_checked = True

    for hypothesis in state.hypotheses:
        h_facts = hypothesis.get("facts", {}) if isinstance(hypothesis, dict) else {}
        if isinstance(h_facts, dict):
            for text_key in ("trigger_reason", "remark", "reason", "source_text"):
                text_value = h_facts.get(text_key)
                if isinstance(text_value, str):
                    _remember_material_shortage(facts, _extract_material_shortage_from_text(text_value))
                    _remember_resource_constraints_from_text(facts, text_value)
                    for batch in _extract_machine_batches_from_text(text_value):
                        _remember_machine_batch(facts, batch)

    for req in getattr(state, "material_requirements", []) or []:
        if req not in facts.material_requirements:
            facts.material_requirements.append(dict(req))

    for step in _business_steps(state):
        action = step.action_name
        observation = step.observation or ""
        if action == "list_delay_cost_orders":
            facts.primary_cost_driver = facts.primary_cost_driver or "delay_cost"
        if action == "calculate_bom_material_shortage":
            facts.material_shortage_checked = True
        if action in {"inspect_item_substitutions", "inspect_task_substitution_for_item"}:
            facts.substitution_checked = True
            if step.status == "no_data":
                facts.actual_substitution_missing = True
        if action == "inspect_machine_production_sequence" and step.status == "ok":
            code = _entity_code(step.entity_after or step.entity_before)
            if code and code not in facts.machine_sequences:
                facts.machine_sequences.append(code)
        if action in {"inspect_task_logs", "inspect_item_logs"} and step.status == "ok":
            _remember_resource_constraints_from_text(facts, observation)
        if action in {"inspect_machine_production_sequence", "inspect_machine_load", "inspect_machine_item_switches"} and step.status == "ok":
            machine_code = _entity_code(step.entity_after or step.entity_before)
            if machine_code:
                constraint_type = "machine_load_or_capacity" if action == "inspect_machine_load" else "production_sequence_or_queue"
                _remember_constraint(
                    facts.machine_constraints,
                    {
                        "machine_code": machine_code,
                        "constraint_type": constraint_type,
                        "source_text": observation,
                    },
                    ("machine_code", "constraint_type"),
                )
        if action == "inspect_machine_tool_switches" and step.status == "ok":
            machine_code = _entity_code(step.entity_after or step.entity_before)
            _remember_constraint(
                facts.tool_constraints,
                {
                    "machine_code": machine_code,
                    "tool_codes": _unique_re_matches(r"tool_\d+", observation),
                    "constraint_type": "tool_switch",
                    "source_text": observation,
                },
                ("machine_code", "constraint_type", "tool_codes"),
            )
        if action == "inspect_task_logs" and step.status == "ok":
            facts.business_logs_found += 1

    if facts.computed_delay_cost is None and all(v is not None for v in (facts.late_quantity, facts.delay_days, facts.backlog_cost)):
        facts.computed_delay_cost = facts.late_quantity * facts.delay_days * facts.backlog_cost  # type: ignore[operator]
    if not facts.primary_cost_driver and facts.task_delay_cost and facts.task_delay_cost > 0:
        facts.primary_cost_driver = "delay_cost"
    if facts.order_code is None and facts.delay_orders:
        facts.order_code = facts.delay_orders[0]
    _scope_report_facts(state, facts)
    return facts


def _direct_delay_chain_closed(facts: ReportFacts) -> bool:
    return (
        (facts.task_delay_cost or 0) > 0
        and bool(facts.order_code)
        and (facts.late_quantity or 0) > 0
        and (facts.delay_days or 0) > 0
        and (facts.backlog_cost or 0) > 0
        and _close_enough(facts.computed_delay_cost, facts.task_delay_cost)
    )


def _build_root_causes(facts: ReportFacts, annotated_steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    roots: list[dict[str, Any]] = []
    key_steps = [s["step_id"] for s in annotated_steps if s.get("is_key_evidence")]
    if _direct_delay_chain_closed(facts):
        roots.append({
            "level": "direct",
            "title": "订单部分数量晚交",
            "description": (
                f"订单 {facts.order_code} 中 {_fmt(facts.late_quantity)} 件延期 {_fmt(facts.delay_days)} 天交付，"
                f"按 {_fmt(facts.backlog_cost)} 元/件/天计费，形成 {_fmt(facts.computed_delay_cost)} 延期成本。"
            ),
            "severity": facts.computed_delay_cost,
            "confidence": "high",
            "supporting_steps": key_steps,
            "supporting_evidence": [
                f"Task delay_cost={_fmt(facts.task_delay_cost)}",
                f"Order late_quantity={_fmt(facts.late_quantity)}",
                f"delay_days={_fmt(facts.delay_days)}",
                f"backlog_cost={_fmt(facts.backlog_cost)}",
                f"computed_delay_cost={_fmt(facts.computed_delay_cost)}",
            ],
        })

    for shortage in facts.material_shortages:
        material = shortage.get("material_item_code") or shortage.get("item_code") or "未知物料"
        shortage_qty = shortage.get("shortage_quantity")
        substitute = shortage.get("substitute_item_code")
        required = shortage.get("required_quantity") or shortage.get("material_required_quantity")
        inventory = shortage.get("inventory_quantity")
        substitute_qty = shortage.get("substitute_available_quantity")
        description = (
            f"生产所需主料 {material} 需求为 {_fmt(required)}，库存为 {_fmt(inventory)}。"
            f"{('可由 ' + str(substitute) + ' 替代，替代料可用量为 ' + _fmt(substitute_qty) + '，') if substitute else ''}"
            f"替代后仍缺 {_fmt(shortage_qty)} 个等效投入物料，可能导致部分订单无法按期生产交付。"
        )
        roots.append({
            "level": "deep",
            "title": f"主料 {material} 及替代料供应不足",
            "description": description,
            "severity": _safe_float(shortage_qty) or 0,
            "confidence": "medium",
            "supporting_steps": [
                s["step_id"] for s in annotated_steps
                if s.get("business_stage") in {"bom", "substitution", "log"}
            ],
            "supporting_evidence": [
                f"{material} required={_fmt(required)}",
                f"{material} inventory={_fmt(inventory)}",
                f"{substitute or 'substitute'} available={_fmt(substitute_qty)}",
                f"shortage_quantity={_fmt(shortage_qty)}",
            ],
        })

    for row in _merge_machine_constraints(facts.machine_constraints):
        machine = row.get("machine_code") or "相关机器"
        if not machine:
            continue
        roots.append({
            "level": "deep",
            "title": f"{machine} 生产队列或产能约束",
            "description": (
                f"当前证据指向 {machine} 的生产顺序、队列位置或负载约束影响了 {facts.finished_item_code or '成品'} 的到期前产出，"
                f"从而导致订单 {facts.order_code} 中 {_fmt(facts.late_quantity)} 件发生晚交。"
            ),
            "severity": facts.computed_delay_cost or facts.task_delay_cost or 0,
            "confidence": "medium",
            "supporting_steps": [
                s["step_id"] for s in annotated_steps
                if s.get("business_stage") in {"machine", "log", "item"}
            ],
            "supporting_evidence": [
                f"machine={machine}",
                f"constraint_type={row.get('constraint_type')}",
                f"late_quantity={_fmt(facts.late_quantity)}",
            ],
        })

    for row in _merge_tool_constraints(facts.tool_constraints):
        machine = row.get("machine_code") or "相关机器"
        tools = row.get("tool_codes") or []
        tool_text = ", ".join(str(tool) for tool in tools) if tools else "相关工装"
        roots.append({
            "level": "deep",
            "title": f"{machine} 工装切换约束",
            "description": (
                f"当前证据指向 {machine} 在生产 {facts.finished_item_code or '成品'} 前后存在 {tool_text} 工装切换，"
                "该切换可能造成生产节奏被打断或队列后移，是晚产和延期成本的深层原因之一。"
            ),
            "severity": facts.computed_delay_cost or facts.task_delay_cost or 0,
            "confidence": "medium",
            "supporting_steps": [
                s["step_id"] for s in annotated_steps
                if s.get("business_stage") in {"machine", "log"}
            ],
            "supporting_evidence": [
                f"machine={machine}",
                f"tools={tool_text}",
                f"constraint_type={row.get('constraint_type')}",
            ],
        })

    if not roots:
        roots.append({
            "level": "direct",
            "title": "延期成本链路尚未完全闭合",
            "description": "当前证据不足以同时确认晚交数量、延期天数、延期单价和 Task 延期成本之间的计算关系。",
            "severity": facts.task_delay_cost or 0,
            "confidence": "low",
            "supporting_steps": key_steps,
            "supporting_evidence": [],
        })
    return roots


def _build_excluded_causes(facts: ReportFacts) -> list[dict[str, str]]:
    excluded: list[dict[str, str]] = []
    if facts.required_quantity is not None and facts.delivered_quantity is not None and (facts.coverage_gap or 0) <= 0:
        excluded.append({
            "title": "订单总量未覆盖",
            "reason": f"订单需求 {_fmt(facts.required_quantity)}，交付 {_fmt(facts.delivered_quantity)}，覆盖缺口为 {_fmt(facts.coverage_gap or 0)}。",
        })
    if facts.material_shortage_checked and not facts.material_shortages:
        excluded.append({
            "title": "BOM 原料短缺",
            "reason": "系统已执行 BOM 原料需求/短缺检查，当前没有形成原料短缺证据。",
        })
    if facts.substitution_checked and facts.actual_substitution_missing:
        excluded.append({
            "title": "实际替代执行异常",
            "reason": "当前没有找到可证明本 Task 在替代执行过程本身发生错误的记录；这不否定替代料库存不足证据。",
        })
    if len(facts.delay_orders) <= 1 and facts.order_code:
        excluded.append({
            "title": "多订单共同导致",
            "reason": f"当前只定位到 1 个延期成本订单：{facts.order_code}。",
        })
    return excluded


def _build_recommendations(facts: ReportFacts, root_causes: list[dict[str, Any]]) -> list[str]:
    order = facts.order_code or "相关订单"
    machine = facts.machine_sequences[0] if facts.machine_sequences else "相关机器"
    recommendations = [
        f"优先复核订单 {order} 的 {_fmt(facts.late_quantity)} 件晚交批次，确认实际交付时间是否晚于订单到期日。",
        "检查晚交批次对应的生产完成时间和交付时间，区分生产完成晚、交付登记晚或交付映射异常。",
        f"检查 {machine} 在到期日前后的生产序列，判断是否存在资源占用、排程顺序靠后或优先级不足。",
    ]
    if facts.coverage_gap is not None and facts.coverage_gap <= 0:
        recommendations.append("由于订单总量已覆盖，后续重点不应放在“是否交付”，而应放在“为什么部分交付发生在到期日之后”。")
    if any(rc.get("level") == "deep" for rc in root_causes):
        recommendations.append("若深层物料短缺证据成立，应同步复核 BOM 原料补货、替代料策略和排程投料逻辑。")
    return recommendations


def _build_recommendations(facts: ReportFacts, root_causes: list[dict[str, Any]]) -> list[str]:
    order = facts.order_code or "相关订单"
    item = facts.finished_item_code or (facts.scoped_item_codes[0] if facts.scoped_item_codes else "相关物料")
    recommendations = [
        f"复核订单 {order} 的晚交批次，确认 {_fmt(facts.late_quantity)} 件晚交是否由生产完成晚、交付登记晚或交付批次绑定晚导致。",
    ]
    if facts.coverage_gap is not None and facts.coverage_gap <= 0:
        recommendations.append(
            f"订单总量已覆盖，优先检查 {item} 的到期前可用产出是否被分配给其他订单，重点核对订单优先级、库存分配口径和 delivery result 的订单映射。"
        )
    if facts.material_shortages:
        for shortage in facts.material_shortages[:2]:
            material = shortage.get("material_item_code") or shortage.get("item_code") or "相关原料"
            substitute = shortage.get("substitute_item_code")
            recommendations.append(
                f"针对已确认短缺的 {material}，补齐缺口 {_fmt(shortage.get('shortage_quantity'))}"
                + (f"，并复核替代料 {substitute} 的可用量与占用情况。" if substitute else "。")
            )
    elif facts.material_shortage_checked:
        recommendations.append("BOM 原料短缺当前未被证据支持，暂不把补料作为首要优化动作，应先排查交付时点和批次分配。")
    merged_machine_constraints = _merge_machine_constraints(facts.machine_constraints)
    merged_tool_constraints = _merge_tool_constraints(facts.tool_constraints)
    if merged_machine_constraints:
        machine = merged_machine_constraints[0].get("machine_code") or "相关机器"
        recommendations.append(
            f"针对 {machine} 的队列/产能约束，优先复核 {item} 晚产批次前后的生产顺序，将当前订单高延期成本批次前移，或转移到可生产 {item} 的低负载设备。"
        )
    if merged_tool_constraints:
        row = merged_tool_constraints[0]
        machine = row.get("machine_code") or "相关机器"
        tools = ", ".join(str(v) for v in (row.get("tool_codes") or [])) or "相关工装"
        recommendations.append(
            f"针对 {machine} 上的 {tools} 工装切换，合并相同工装连续生产窗口，减少到期日前切换次数，并评估是否为 {item} 预留固定工装窗口。"
        )
    machines = facts.scoped_machine_codes or facts.machine_sequences
    if machines and not (merged_machine_constraints or merged_tool_constraints):
        recommendations.append(
            f"复核 {', '.join(machines[:3])} 在订单到期日前后的生产序列，只在确认当前订单被低优先级批次挤占后再调整排程。"
        )
    if not recommendations:
        recommendations.append("继续补查订单交付、生产批次和成本映射证据后再给出优化动作。")
    return recommendations[:6]


def _format_item_overview(facts: ReportFacts, item: dict[str, Any]) -> str:
    item_code = item.get("item_code")
    required_quantity = item.get("required_quantity")
    inventory_quantity = item.get("inventory_quantity")
    total_produced = item.get("total_produced")
    role = "item"

    for shortage in facts.material_shortages:
        if item_code == shortage.get("finished_item_code"):
            role = "finished"
            required_quantity = required_quantity if required_quantity is not None else facts.required_quantity
        if item_code == shortage.get("material_item_code"):
            role = "material"
            required_quantity = required_quantity if required_quantity is not None else (
                shortage.get("required_quantity") or shortage.get("material_required_quantity")
            )
            inventory_quantity = inventory_quantity if inventory_quantity is not None else shortage.get("inventory_quantity")
        if item_code == shortage.get("substitute_item_code"):
            role = "substitute"
            inventory_quantity = inventory_quantity if inventory_quantity is not None else shortage.get("substitute_available_quantity")

    if role == "item" and required_quantity is None and total_produced is not None and facts.required_quantity is not None:
        role = "finished"
        required_quantity = facts.required_quantity

    if role == "substitute":
        produced_text = _fmt(total_produced) if total_produced is not None else "当前 Task 无生产记录"
        return f"{item_code}：替代可用={_fmt(inventory_quantity)}，当前Task产出={produced_text}"

    produced_text = _fmt(total_produced) if total_produced is not None else "当前 Task 无生产记录"
    if role == "material":
        return f"{item_code}：BOM需求={_fmt(required_quantity)}，库存={_fmt(inventory_quantity)}，当前Task产出={produced_text}"

    return f"{item_code}：订单需求={_fmt(required_quantity)}，库存={_fmt(inventory_quantity)}，任务产出={produced_text}"


def _build_reasoning_process(facts: ReportFacts) -> list[str]:
    process = [
        f"任务成本层面：Task {facts.task_id} 的 delay_cost={_fmt(facts.task_delay_cost)}，total_cost={_fmt(facts.task_total_cost)}，主要成本驱动项为 {facts.primary_cost_driver or '未识别'}。",
        f"订单定位层面：系统定位到延期成本订单 {facts.order_code or '未定位'}。",
        f"订单交付层面：需求量={_fmt(facts.required_quantity)}，交付量={_fmt(facts.delivered_quantity)}，晚交量={_fmt(facts.late_quantity)}，延期天数={_fmt(facts.delay_days)}，覆盖缺口={_fmt(facts.coverage_gap)}。",
        f"延期成本计算层面：{_fmt(facts.late_quantity)} × {_fmt(facts.delay_days)} × {_fmt(facts.backlog_cost)} = {_fmt(facts.computed_delay_cost)}。",
    ]
    if facts.key_items:
        item_desc = "；".join(
            _format_item_overview(facts, item)
            for item in facts.key_items[:3]
        )
        process.append(f"物料/BOM/资源层面：系统继续排查了 {item_desc}。")
    if facts.machine_sequences:
        process.append(f"机器层面：系统检查到相关机器/生产序列：{', '.join(facts.machine_sequences[:3])}。")
    return process


def _format_final_answer(
    facts: ReportFacts,
    root_causes: list[dict[str, Any]],
    excluded_causes: list[dict[str, str]],
    recommendations: list[str],
) -> str:
    direct_closed = _direct_delay_chain_closed(facts)
    if facts.coverage_gap is None:
        coverage_phrase = "覆盖缺口尚未确认"
        focus_phrase = "需要先确认订单总量覆盖情况"
    elif facts.coverage_gap <= 0:
        coverage_phrase = "已覆盖"
        focus_phrase = "问题重点不是订单总量是否交付，而是交付时点"
    else:
        coverage_phrase = f"存在 {_fmt(facts.coverage_gap)} 的覆盖缺口"
        focus_phrase = "订单总量覆盖缺口也需要同步排查"
    core = (
        f"任务 {facts.task_id} 的延期成本为 {_fmt(facts.task_delay_cost)}，来自订单 {facts.order_code} 的部分晚交。"
        f"该订单需求量为 {_fmt(facts.required_quantity)}，最终交付量为 {_fmt(facts.delivered_quantity)}，"
        f"说明订单总量{coverage_phrase}；"
        f"但其中 {_fmt(facts.late_quantity)} 件延期 {_fmt(facts.delay_days)} 天交付。"
        f"按照延期单价 {_fmt(facts.backlog_cost)} 元/件/天计算，形成 "
        f"{_fmt(facts.late_quantity)} × {_fmt(facts.delay_days)} × {_fmt(facts.backlog_cost)} = {_fmt(facts.computed_delay_cost)} 的延期成本。"
    )
    if direct_closed:
        core += " 因此，本次已闭合的直接根因是：订单部分数量晚交导致延期成本。"
    else:
        core += " 但当前证据尚未完全闭合延期成本计算链路，需要补充关键字段或映射关系。"

    lines = [
        "## 问题理解",
        "",
        f"用户问题：{facts.question}",
        f"分析入口：{facts.entry_type} {facts.entry_id}",
        f"分析意图：{facts.intent or 'delay_rca'}",
        "",
        "## 核心结论",
        "",
        core,
        "",
        "## 证据链分析",
        "",
        "### 1. 任务成本层面",
        "",
        f"Task {facts.task_id} 的 total_cost={_fmt(facts.task_total_cost)}，其中 delay_cost={_fmt(facts.task_delay_cost)}，主要成本驱动项为 {facts.primary_cost_driver or '未识别'}。",
        "",
        "### 2. 订单定位层面",
        "",
        f"系统定位到延期成本订单 {facts.order_code or '未定位'}。当前定位到的延期成本订单数量为 {len(facts.delay_orders) or 0}。",
        "",
        "### 3. 订单交付层面",
        "",
        f"订单需求量为 {_fmt(facts.required_quantity)}，实际交付量为 {_fmt(facts.delivered_quantity)}，覆盖缺口为 {_fmt(facts.coverage_gap)}。"
        f"这说明{focus_phrase}；其中 {_fmt(facts.late_quantity)} 件发生晚交，最大延期 {_fmt(facts.delay_days)} 天。",
        "",
        "### 4. 延期成本计算层面",
        "",
        f"延期成本公式为：晚交量 × 延期天数 × 延期单价 = 延期成本。"
        f"本次为 {_fmt(facts.late_quantity)} × {_fmt(facts.delay_days)} × {_fmt(facts.backlog_cost)} = {_fmt(facts.computed_delay_cost)}。"
        f"该结果与 Task delay_cost={_fmt(facts.task_delay_cost)} {'一致' if direct_closed else '尚未完全一致'}。",
        "",
        "### 5. 物料 / BOM / 资源层面",
        "",
    ]

    if facts.key_items:
        item_lines = []
        for item in facts.key_items[:3]:
            item_lines.append(_format_item_overview(facts, item))
        lines.append("系统继续排查了关键物料、BOM、替代料和机器生产证据：" + "；".join(item_lines) + "。")
        lines.append("字段说明：成品使用订单需求；BOM 主料使用按单耗计算出的原料需求；替代料使用可替代库存量。若写“当前 Task 无生产记录”，表示当前数据没有该物料在本任务中的生产结果，而不是系统漏查。")
    else:
        lines.append("系统尚未形成足够的物料、BOM 或机器层证据。")
    if facts.material_shortage_checked:
        if facts.material_shortages:
            shortage_desc = "；".join(
                f"{s.get('material_item_code')} 需求={_fmt(s.get('required_quantity') or s.get('material_required_quantity'))}，"
                f"库存={_fmt(s.get('inventory_quantity'))}，替代料={s.get('substitute_item_code') or '-'}，"
                f"替代可用={_fmt(s.get('substitute_available_quantity'))}，缺口={_fmt(s.get('shortage_quantity'))}"
                for s in facts.material_shortages[:3]
            )
            lines.append(f"BOM 原料短缺证据：{shortage_desc}。")
        else:
            lines.append("BOM 原料短缺检查未形成短缺证据，因此不能把 BOM 原料短缺作为当前主要根因。")
    if facts.machine_production_batches:
        batch_desc = "；".join(
            f"{b.get('machine_code')} 生产 {b.get('item_code')} 数量={_fmt(b.get('produced_quantity'))}"
            + (f"，日期={b.get('production_day')}" if b.get("production_day") else "")
            for b in facts.machine_production_batches[:5]
        )
        lines.append(f"机器/生产批次证据：{batch_desc}。这些批次可与订单到期日和晚交批次对齐，判断是否由于生产时点靠后导致晚交。")
    if facts.machine_sequences:
        lines.append(f"机器/生产序列已被排查，相关机器包括：{', '.join(facts.machine_sequences[:3])}。这些证据可用于继续判断生产时点或排程顺序。")

    lines.extend(["", "## 可能根因", ""])
    for cause in root_causes:
        label = "直接根因" if cause.get("level") == "direct" else "深层原因"
        lines.append(f"### {label}：{cause.get('title')}")
        lines.append("")
        lines.append(str(cause.get("description") or ""))
        lines.append("")
        supporting = cause.get("supporting_evidence") or []
        if supporting:
            lines.append("支持证据：" + "；".join(str(v) for v in supporting) + "。")
            lines.append("")

    lines.extend(["## 已排除或暂不支持的原因", ""])
    if excluded_causes:
        for index, cause in enumerate(excluded_causes, 1):
            lines.append(f"{index}. **{cause['title']}**：{cause['reason']}")
    else:
        lines.append("当前没有足够证据明确排除其他原因。")

    lines.extend(["", "## 处理建议", ""])
    for index, recommendation in enumerate(recommendations, 1):
        lines.append(f"{index}. {recommendation}")
    lines.append("")
    return "\n".join(lines)


def _step_is_in_scope(step: Any, facts: ReportFacts) -> bool:
    if not facts.scoped_item_codes:
        return True
    action = getattr(step, "action_name", "")
    if action in {
        "inspect_cost_profile",
        "list_delay_cost_orders",
        "list_late_delivery_orders",
        "calculate_order_coverage_gap",
        "inspect_order_deliveries",
        "inspect_order_delay_cost",
        "inspect_order_demand",
        "rank_order_items",
        "diagnose_delivery_mapping",
    }:
        return True
    item_codes = _step_item_codes(step)
    return not item_codes or bool(item_codes.intersection(set(facts.scoped_item_codes)))


def _scoped_business_steps(state: Any, facts: ReportFacts) -> list[Any]:
    return [step for step in _business_steps(state) if _step_is_in_scope(step, facts)]


def _format_key_step_lines(annotated_steps: list[dict[str, Any]], limit: int = 8) -> list[str]:
    lines: list[str] = []
    for step in annotated_steps:
        if step.get("is_debug_only"):
            continue
        action = step.get("action_name") or "-"
        finding = str(step.get("finding") or "").strip()
        if not finding:
            continue
        lines.append(f"- `{action}`：{finding}")
        if len(lines) >= limit:
            break
    return lines


def _direct_conclusion(facts: ReportFacts) -> str:
    if _direct_delay_chain_closed(facts):
        return (
            f"任务 {facts.task_id} 的延期成本为 {_fmt(facts.task_delay_cost)}，直接来自订单 {facts.order_code} 的部分晚交："
            f"{_fmt(facts.late_quantity)} 件晚交 {_fmt(facts.delay_days)} 天，延期单价 {_fmt(facts.backlog_cost)}，"
            f"计算得到 {_fmt(facts.computed_delay_cost)}，与 Task delay_cost 一致。"
        )
    return (
        f"任务 {facts.task_id} 存在延期成本证据，但当前还没有完整闭合晚交数量、延期天数、延期单价和 Task delay_cost 之间的计算链路。"
    )


def _deep_assessment_lines(facts: ReportFacts) -> list[str]:
    lines: list[str] = []
    if facts.material_shortage_checked:
        if facts.material_shortages:
            for row in facts.material_shortages[:3]:
                material = row.get("material_item_code") or row.get("item_code") or "-"
                lines.append(
                    f"- BOM/替代料分支支持异常：{material} 需求={_fmt(row.get('required_quantity') or row.get('material_required_quantity'))}，"
                    f"库存={_fmt(row.get('inventory_quantity'))}，替代后缺口={_fmt(row.get('shortage_quantity'))}。"
                )
        else:
            lines.append("- BOM 原料短缺分支已检查，当前证据未形成短缺结论。")
    if facts.machine_production_batches:
        batch_desc = "；".join(
            f"{row.get('machine_code')} 生产 {row.get('item_code')} 数量={_fmt(row.get('produced_quantity'))}"
            + (f"，日期={row.get('production_day')}" if row.get("production_day") else "")
            for row in facts.machine_production_batches[:4]
        )
        lines.append(f"- 生产批次证据：{batch_desc}。")
    merged_machine_constraints = _merge_machine_constraints(facts.machine_constraints)
    merged_tool_constraints = _merge_tool_constraints(facts.tool_constraints)
    if merged_machine_constraints:
        machine_desc = "；".join(
            f"{row.get('machine_code')}={row.get('constraint_type')}"
            for row in merged_machine_constraints[:4]
        )
        lines.append(f"- 机器分支证据：{machine_desc}。")
    if merged_tool_constraints:
        tool_desc = "；".join(
            f"{row.get('machine_code') or '相关机器'} 工装={','.join(str(v) for v in (row.get('tool_codes') or [])) or '-'}"
            for row in merged_tool_constraints[:4]
        )
        lines.append(f"- 工装分支证据：{tool_desc}。")
    if not facts.machine_production_batches and not merged_machine_constraints and not merged_tool_constraints and (facts.scoped_machine_codes or facts.machine_sequences):
        machines = facts.scoped_machine_codes or facts.machine_sequences
        lines.append(f"- 已定位相关生产资源：{', '.join(machines[:5])}，但当前证据尚不足以证明设备产能或排程顺序就是根因。")
    if not lines:
        lines.append("- 当前没有足够的物料、设备、工装或映射证据支撑深层根因结论。")
    return lines


def _root_judgement_lines(facts: ReportFacts, root_causes: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    if _direct_delay_chain_closed(facts):
        lines.append(
            f"- 直接成本来源：订单 {facts.order_code} 部分数量晚交。这个结论解释了延期成本如何产生，但还不是生产/物料层面的深层根因。"
        )
    deep_causes = [cause for cause in root_causes if cause.get("level") == "deep"]
    if deep_causes:
        for cause in deep_causes:
            lines.append(f"- 深层根因：{cause.get('title')}。{cause.get('description')}")
    elif facts.coverage_gap is not None and facts.coverage_gap <= 0:
        lines.append(
            "- 深层判断：订单总量已覆盖，因此问题重点不是“是否交付”，而是为什么部分数量发生在到期日之后。"
            "若 BOM 短缺和设备产能没有形成支持证据，应优先转向交付批次绑定、订单优先级、库存分配或交付映射口径。"
        )
    else:
        lines.append("- 深层判断：当前证据仍不足，需要继续确认订单覆盖、生产完成时间和上游约束。")
    return lines


def _format_evidence_driven_answer(
    facts: ReportFacts,
    root_causes: list[dict[str, Any]],
    excluded_causes: list[dict[str, str]],
    recommendations: list[str],
    annotated_steps: list[dict[str, Any]],
) -> str:
    lines = [
        "## 问题理解",
        "",
        f"用户问题：{facts.question}",
        f"分析入口：{facts.entry_type} {facts.entry_id}",
        f"分析意图：{facts.intent or 'delay_rca'}",
        "",
        "## 结论摘要",
        "",
        _direct_conclusion(facts),
        "",
        "## 关键证据链",
        "",
    ]
    lines.extend(_format_key_step_lines(annotated_steps) or ["- 当前没有可用于报告的关键业务步骤。"])
    lines.extend(["", "## 分支判断", ""])
    lines.extend(_deep_assessment_lines(facts))
    lines.extend(["", "## 根因判断", ""])
    lines.extend(_root_judgement_lines(facts, root_causes))
    lines.extend(["", "## 已排除或暂不支持", ""])
    if excluded_causes:
        for index, cause in enumerate(excluded_causes, 1):
            lines.append(f"{index}. **{cause['title']}**：{cause['reason']}")
    else:
        lines.append("当前没有足够证据明确排除其他原因。")
    lines.extend(["", "## 处理建议", ""])
    for index, recommendation in enumerate(recommendations, 1):
        lines.append(f"{index}. {recommendation}")
    return "\n".join(lines) + "\n"


def _answer_goal_type(state: Any) -> str:
    goal = getattr(state, "answer_goal", {}) or {}
    if isinstance(goal, dict):
        return str(goal.get("goal_type") or "")
    return ""


def _format_goal_answer(
    state: Any,
    facts: ReportFacts,
    root_causes: list[dict[str, Any]],
    excluded_causes: list[dict[str, str]],
    recommendations: list[str],
    annotated_steps: list[dict[str, Any]] | None = None,
) -> str:
    goal_type = _answer_goal_type(state)
    if goal_type == "enumeration":
        return _format_enumeration_answer(facts)
    if goal_type == "verification":
        return _format_verification_answer(facts, root_causes, excluded_causes)
    if goal_type == "aggregation":
        return _format_aggregation_answer(facts, root_causes, excluded_causes)
    return _format_evidence_driven_answer(
        facts,
        root_causes,
        excluded_causes,
        recommendations,
        annotated_steps or [],
    )


def _format_enumeration_answer(facts: ReportFacts) -> str:
    orders = facts.delay_orders or ([facts.order_code] if facts.order_code else [])
    unique_orders: list[str] = []
    for order in orders:
        if order and order not in unique_orders:
            unique_orders.append(str(order))

    lines = [
        "## 问题理解",
        "",
        f"用户要查询任务 {facts.task_id} 下的延迟订单列表。本次问题属于列表查询，不展开物料、设备、工装等深层根因分析。",
        "",
        "## 查询结果",
        "",
    ]

    if not unique_orders:
        lines.append("当前证据中没有找到延迟订单。")
    else:
        lines.append(f"共找到 {len(unique_orders)} 个延迟订单：")
        lines.append("")
        for order in unique_orders:
            details = []
            if facts.late_quantity is not None:
                details.append(f"晚交数量：{_fmt(facts.late_quantity)}")
            if facts.delay_days is not None:
                details.append(f"最大延期天数：{_fmt(facts.delay_days)}")
            if facts.backlog_cost is not None:
                details.append(f"延期单价：{_fmt(facts.backlog_cost)}")
            if facts.computed_delay_cost is not None:
                details.append(f"延期成本：{_fmt(facts.computed_delay_cost)}")
            elif facts.task_delay_cost is not None and len(unique_orders) == 1:
                details.append(f"延期成本：{_fmt(facts.task_delay_cost)}")
            suffix = f"（{'；'.join(details)}）" if details else ""
            lines.append(f"- {order}{suffix}")

    lines.extend([
        "",
        "## 查询依据",
        "",
    ])
    if facts.task_delay_cost is not None:
        lines.append(f"- `inspect_cost_profile` 确认任务 delay_cost={_fmt(facts.task_delay_cost)}。")
    if unique_orders:
        lines.append("- `list_delay_cost_orders` 返回上述订单存在延期成本证据。")
    if facts.late_quantity is not None or facts.delay_days is not None:
        lines.append(f"- 当前证据显示晚交数量={_fmt(facts.late_quantity)}，延期天数={_fmt(facts.delay_days)}。")

    lines.extend([
        "",
        "## 未展开内容",
        "",
        "本问题目标是列出延迟订单，因此没有继续分析 BOM、库存、设备负载、工装约束等深层原因。需要原因分析时，可以继续追问某个订单为什么延迟。",
        "",
    ])
    return "\n".join(lines)


def _format_verification_answer(
    facts: ReportFacts,
    root_causes: list[dict[str, Any]],
    excluded_causes: list[dict[str, str]],
) -> str:
    lines = [
        "## 问题理解",
        "",
        f"用户问题：{facts.question}",
        "",
        "## 判断结论",
        "",
    ]
    if root_causes and root_causes[0].get("confidence") != "low":
        lines.append("当前证据支持存在相关异常，但是否完全等同于用户假设，需要结合下列证据判断。")
    else:
        lines.append("当前证据不足以支持该假设。")
    lines.extend(["", "## 证据", ""])
    for cause in root_causes:
        supporting = cause.get("supporting_evidence") or []
        if supporting:
            lines.append(f"- {cause.get('title')}：{'；'.join(str(v) for v in supporting)}")
    if excluded_causes:
        lines.extend(["", "## 反向证据或已排除项", ""])
        for item in excluded_causes:
            lines.append(f"- {item.get('title')}：{item.get('reason')}")
    return "\n".join(lines)


def _format_aggregation_answer(
    facts: ReportFacts,
    root_causes: list[dict[str, Any]],
    excluded_causes: list[dict[str, str]],
) -> str:
    lines = [
        "## 问题理解",
        "",
        f"用户问题：{facts.question}",
        "",
        "## 汇总结果",
        "",
    ]
    if facts.delay_orders:
        lines.append(f"当前定位到 {len(facts.delay_orders)} 个延期相关订单：{', '.join(facts.delay_orders)}。")
    if root_causes:
        lines.append("当前可归纳的主要原因或证据链如下：")
        for cause in root_causes:
            lines.append(f"- {cause.get('title')}：{cause.get('description')}")
    if excluded_causes:
        lines.extend(["", "## 已排除或暂不支持", ""])
        for item in excluded_causes:
            lines.append(f"- {item.get('title')}：{item.get('reason')}")
    return "\n".join(lines)


def handle_get_reasoning_graph(input_data: dict) -> str:
    """Return current RCA graph, trace and evidence for frontend visualization/debug."""
    session_id = input_data.get("session_id", "")

    if session_id not in SESSION_STORE:
        return json.dumps({"error": f"unknown session: {session_id}"})

    state = SESSION_STORE[session_id]

    nodes = []
    for entity in state.visited_entities.values():
        nodes.append({
            "id": entity.id,
            "type": entity.type,
            "label": entity.label,
            "key": entity.key,
            "summary": entity.summary,
            "visual": entity.visual,
        })

    if state.current_entity and state.current_entity.id not in state.visited_entities:
        nodes.append({
            "id": state.current_entity.id,
            "type": state.current_entity.type,
            "label": state.current_entity.label,
            "key": state.current_entity.key,
            "summary": state.current_entity.summary,
            "visual": state.current_entity.visual,
        })

    for entity in state.frontier_entities[:10]:
        nodes.append({
            "id": entity.id,
            "type": entity.type,
            "label": entity.label,
            "key": entity.key,
            "summary": entity.summary,
            "visual": {"status": "frontier", "severity": "normal"},
        })

    edges = []
    for edge in state.visited_edges.values():
        edges.append({
            "id": edge.id,
            "source": edge.source,
            "target": edge.target,
            "relation": edge.relation,
            "properties": edge.properties,
            "source_table": edge.source_table,
            "source_row_id": edge.source_row_id,
            "visual": edge.visual,
        })

    steps = []
    for step in state.reasoning_trace:
        steps.append({
            "step_id": step.step_id,
            "action_name": step.action_name,
            "entity_before": step.entity_before.id if step.entity_before else None,
            "entity_after": step.entity_after.id if step.entity_after else None,
            "observation": step.observation[:200],
            "added_entity_ids": step.added_entity_ids,
            "added_edge_ids": step.added_edge_ids,
            "evidence_ids": step.evidence_ids,
            "status": step.status,
            **_annotate_step(step),
        })

    return json.dumps({
        "session_id": session_id,
        "current_entity_id": state.current_entity.id if state.current_entity else None,
        "nodes": nodes,
        "edges": edges,
        "steps": steps,
        "frontier_entities": [
            {"id": e.id, "type": e.type, "summary": e.summary}
            for e in state.frontier_entities[:5]
        ],
        "evidence_summary": get_evidence_summary(state),
    }, ensure_ascii=False)


def handle_synthesize_current_evidence(input_data: dict) -> str:
    """Generate a business-readable RCA report from the current session evidence."""
    session_id = input_data.get("session_id", "")

    if session_id not in SESSION_STORE:
        return json.dumps({"error": f"unknown session: {session_id}"})

    state = SESSION_STORE[session_id]
    facts = _extract_report_facts(state)
    scoped_steps = _scoped_business_steps(state, facts)
    annotated_steps = [_annotate_step(step) for step in scoped_steps]
    reasoning_process = _build_reasoning_process(facts)
    root_causes = _build_root_causes(facts, annotated_steps)
    excluded_causes = _build_excluded_causes(facts)
    recommendations = _build_recommendations(facts, root_causes)
    insufficient: list[str] = []
    for step in state.reasoning_trace:
        if _is_debug_step(step):
            continue
        insufficient.extend(getattr(step, "missing_evidence", []) or [])
    insufficient = sorted(set(insufficient))

    final_answer = _format_goal_answer(
        state,
        facts,
        root_causes,
        excluded_causes,
        recommendations,
        annotated_steps,
    )
    synthesis = SynthesisResult(
        question_understanding=(
            f"用户问题：{state.question}。分析入口：{facts.entry_type} {facts.entry_id}。"
            f"分析意图：{facts.intent or 'delay_rca'}。"
        ),
        reasoning_process=reasoning_process,
        possible_root_causes=root_causes,
        recommendations=recommendations,
        evidence_ids=get_all_evidence_ids(state),
        insufficient_evidence=insufficient,
        excluded_causes=excluded_causes,
        final_answer=final_answer,
    )
    payload = synthesis.model_dump()
    payload["report_facts"] = facts.__dict__
    payload["answer_goal"] = getattr(state, "answer_goal", {}) or {}
    payload["answer_goal_type"] = _answer_goal_type(state)
    payload["business_steps"] = annotated_steps
    payload["debug_trace"] = [
        {
            "step_id": step.step_id,
            "action_name": step.action_name,
            "status": step.status,
            "observation": step.observation,
            "evidence_ids": step.evidence_ids,
            "entity_before": step.entity_before.model_dump() if step.entity_before else None,
            "entity_after": step.entity_after.model_dump() if step.entity_after else None,
        }
        for step in state.reasoning_trace
    ]
    return json.dumps(payload, ensure_ascii=False)
