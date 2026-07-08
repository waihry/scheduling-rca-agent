from __future__ import annotations

import json
import re
from typing import Any


STATUS_UNCHECKED = "unchecked"
STATUS_CHECKING = "checking"
STATUS_SUPPORTED = "supported"
STATUS_RULED_OUT = "ruled_out"
STATUS_UNCERTAIN = "uncertain"


BRANCHES: dict[str, dict[str, Any]] = {
    "delay_cost_symptom": {
        "label": "delay cost symptom",
        "parent": None,
        "actions": ["inspect_cost_profile", "list_delay_cost_orders", "inspect_order_delay_cost"],
    },
    "delayed_order_cost": {
        "label": "delayed order cost",
        "parent": "delay_cost_symptom",
        "actions": ["list_delay_cost_orders", "inspect_order_delay_cost", "inspect_order_deliveries"],
    },
    "order_coverage_gap": {
        "label": "order demand/delivery coverage gap",
        "parent": "delayed_order_cost",
        "actions": ["inspect_order_demand", "calculate_order_coverage_gap", "list_uncovered_orders"],
    },
    "order_partially_late_delivered": {
        "label": "order fully delivered but partially late",
        "parent": "delayed_order_cost",
        "actions": ["inspect_order_deliveries", "list_late_delivery_orders", "list_task_delivery_relations"],
    },
    "finished_item_late_output": {
        "label": "finished item partial late output",
        "parent": "order_partially_late_delivered",
        "actions": ["inspect_order_demand", "rank_order_items", "inspect_item_production", "inspect_item_logs"],
    },
    "upstream_material_constraint": {
        "label": "BOM material constraint",
        "parent": "finished_item_late_output",
        "actions": [
            "inspect_item_bom_materials",
            "calculate_bom_material_requirements",
            "calculate_bom_material_shortage",
            "inspect_item_inventory",
            "inspect_item_substitutions",
            "inspect_task_substitution_for_item",
        ],
    },
    "machine_constraint": {
        "label": "machine capacity/schedule constraint",
        "parent": "finished_item_late_output",
        "actions": [
            "inspect_item_resources",
            "inspect_item_production",
            "inspect_machine_production_sequence",
            "inspect_machine_load",
            "inspect_machine_calendar",
            "inspect_machine_item_switches",
        ],
    },
    "tool_constraint": {
        "label": "tool availability/switch constraint",
        "parent": "finished_item_late_output",
        "actions": [
            "inspect_item_resources",
            "inspect_tool_usage",
            "inspect_tool_availability",
            "inspect_machine_tool_switches",
        ],
    },
    "substitution_constraint": {
        "label": "substitution constraint",
        "parent": "finished_item_late_output",
        "actions": ["inspect_item_substitutions", "inspect_task_substitution_for_item", "list_task_substitution_relations"],
    },
    "process_or_setup_constraint": {
        "label": "process/setup/switching constraint",
        "parent": "finished_item_late_output",
        "actions": ["inspect_machine_item_switches", "inspect_machine_tool_switches", "inspect_cost_profile"],
    },
    "data_consistency_issue": {
        "label": "data mapping or evidence consistency issue",
        "parent": None,
        "actions": ["diagnose_task_data_presence", "diagnose_cost_mapping", "diagnose_delivery_mapping"],
    },
}


ACTION_TO_GAPS: dict[str, list[str]] = {
    "inspect_cost_profile": ["task_cost_profile"],
    "list_delay_cost_orders": ["affected_orders"],
    "list_late_delivery_orders": ["late_order_list"],
    "inspect_order_delay_cost": ["delay_cost_formula"],
    "inspect_order_deliveries": ["late_quantity", "delay_days", "delivery_quantity"],
    "inspect_order_demand": ["finished_item_identified", "order_demand"],
    "rank_order_items": ["finished_item_identified", "high_impact_item"],
    "calculate_order_coverage_gap": ["coverage_gap"],
    "list_uncovered_orders": ["coverage_gap"],
    "list_task_delivery_relations": ["delivery_relations"],
    "inspect_item_inventory": ["item_inventory"],
    "inspect_item_bom_materials": ["bom_structure_known"],
    "calculate_bom_material_requirements": ["material_required_quantity"],
    "calculate_bom_material_shortage": ["material_shortage_result"],
    "inspect_item_substitutions": ["substitution_master_data"],
    "inspect_task_substitution_for_item": ["substitution_execution"],
    "list_task_substitution_relations": ["substitution_execution"],
    "inspect_item_production": ["production_output", "producing_machine"],
    "inspect_item_resources": ["machine_or_tool_candidates"],
    "inspect_item_logs": ["business_log_evidence"],
    "inspect_machine_production_sequence": ["production_sequence"],
    "inspect_machine_load": ["machine_load"],
    "inspect_machine_calendar": ["machine_calendar"],
    "inspect_machine_item_switches": ["item_switch_loss"],
    "inspect_machine_tool_switches": ["tool_switch_loss"],
    "inspect_tool_usage": ["tool_usage"],
    "inspect_tool_availability": ["tool_availability"],
    "diagnose_task_data_presence": ["task_data_presence"],
    "diagnose_cost_mapping": ["cost_mapping"],
    "diagnose_delivery_mapping": ["delivery_mapping"],
}


def filter_available_actions(state: Any, available_actions: list[Any]) -> dict[str, Any]:
    current_id = _current_entity_id(state)
    executed = _executed_on_entity(state, current_id)
    filtered: list[Any] = []
    blocked: list[dict[str, str]] = []
    for action in available_actions:
        name = getattr(action, "name", "")
        if name in executed:
            blocked.append({
                "action_name": name,
                "reason": "same entity/action/empty arguments already succeeded",
            })
            continue
        filtered.append(action)
    return {
        "available_actions": filtered,
        "executed_actions_on_current_entity": sorted(executed),
        "blocked_repeat_actions": blocked,
    }


def build_cause_tree_guidance(state: Any, available_action_names: list[str]) -> dict[str, Any]:
    successful = _successful_action_names(state)
    rejected = _rejected_action_names(state)
    branch_status = _branch_statuses(state, successful)
    active_branch = _active_branch(state, branch_status)
    preferred = _preferred_actions(active_branch, available_action_names, branch_status)
    supported = [name for name, status in branch_status.items() if status == STATUS_SUPPORTED]
    ruled_out = [name for name, status in branch_status.items() if status == STATUS_RULED_OUT]
    uncertain = [name for name, status in branch_status.items() if status == STATUS_UNCERTAIN]
    unchecked = [name for name, status in branch_status.items() if status == STATUS_UNCHECKED]
    checking = [name for name, status in branch_status.items() if status == STATUS_CHECKING]
    return {
        "supported": supported,
        "ruled_out": ruled_out,
        "uncertain": uncertain,
        "checking": checking,
        "unchecked": unchecked,
        "active_branch": active_branch,
        "active_gaps": _active_gaps(active_branch, preferred),
        "preferred_actions_on_current_entity": preferred,
        "backtrack_hint": _backtrack_hint(state, active_branch, preferred, unchecked, uncertain),
        "recent_rejected_actions": rejected[-5:],
        "branch_status": branch_status,
    }


def deep_rca_missing_branches(cause_tree_summary: dict[str, Any]) -> list[str]:
    supported = set(cause_tree_summary.get("supported") or [])
    ruled_out = set(cause_tree_summary.get("ruled_out") or [])
    uncertain = set(cause_tree_summary.get("uncertain") or [])
    checking = set(cause_tree_summary.get("checking") or [])
    unresolved = set(cause_tree_summary.get("unchecked") or [])
    missing: list[str] = []

    if "delay_cost_symptom" not in supported:
        missing.append("delay_cost_symptom")
    if "delayed_order_cost" not in supported:
        missing.append("delayed_order_cost")

    if "finished_item_late_output" in supported:
        for branch in ("upstream_material_constraint", "machine_constraint", "tool_constraint"):
            if branch in supported or branch in ruled_out or branch in uncertain or branch in checking:
                continue
            if branch in unresolved:
                missing.append(branch)

    if not any(branch in supported for branch in ("upstream_material_constraint", "machine_constraint", "tool_constraint", "process_or_setup_constraint")):
        if "finished_item_late_output" in supported:
            missing.append("supported_deep_cause_branch")

    return sorted(set(missing))


def _branch_statuses(state: Any, successful: set[str]) -> dict[str, str]:
    statuses = {branch: STATUS_UNCHECKED for branch in BRANCHES}

    if successful.intersection({"inspect_cost_profile", "list_delay_cost_orders", "inspect_order_delay_cost"}):
        statuses["delay_cost_symptom"] = STATUS_SUPPORTED
    if successful.intersection({"list_delay_cost_orders", "inspect_order_delay_cost"}):
        statuses["delayed_order_cost"] = STATUS_SUPPORTED

    if "calculate_order_coverage_gap" in successful or "list_uncovered_orders" in successful:
        if _action_status(state, "list_uncovered_orders") == "no_data" or _coverage_gap_zero(state):
            statuses["order_coverage_gap"] = STATUS_RULED_OUT
        else:
            statuses["order_coverage_gap"] = STATUS_SUPPORTED

    if successful.intersection({"inspect_order_deliveries", "list_late_delivery_orders", "list_task_delivery_relations"}):
        statuses["order_partially_late_delivered"] = STATUS_SUPPORTED

    if successful.intersection({"inspect_item_production", "inspect_item_logs"}):
        statuses["finished_item_late_output"] = STATUS_SUPPORTED

    if "calculate_bom_material_shortage" in successful:
        statuses["upstream_material_constraint"] = STATUS_RULED_OUT if _material_shortage_ruled_out(state) else STATUS_SUPPORTED
    elif successful.intersection({"inspect_item_bom_materials", "calculate_bom_material_requirements", "inspect_item_inventory"}):
        statuses["upstream_material_constraint"] = STATUS_CHECKING

    if successful.intersection({"inspect_machine_production_sequence", "inspect_machine_load", "inspect_machine_calendar"}):
        statuses["machine_constraint"] = STATUS_SUPPORTED
    elif successful.intersection({"inspect_item_production", "inspect_item_resources"}):
        statuses["machine_constraint"] = STATUS_CHECKING

    if successful.intersection({"inspect_tool_usage", "inspect_tool_availability", "inspect_machine_tool_switches"}):
        statuses["tool_constraint"] = STATUS_SUPPORTED
    elif "inspect_item_resources" in successful:
        statuses["tool_constraint"] = STATUS_CHECKING

    if successful.intersection({"inspect_item_substitutions", "inspect_task_substitution_for_item", "list_task_substitution_relations"}):
        if _substitution_ruled_out(state):
            statuses["substitution_constraint"] = STATUS_RULED_OUT
        else:
            statuses["substitution_constraint"] = STATUS_CHECKING

    if successful.intersection({"inspect_machine_item_switches", "inspect_machine_tool_switches"}):
        statuses["process_or_setup_constraint"] = STATUS_SUPPORTED

    if successful.intersection({"diagnose_task_data_presence", "diagnose_cost_mapping", "diagnose_delivery_mapping"}):
        statuses["data_consistency_issue"] = STATUS_CHECKING

    if _material_evidence_conflict(state):
        statuses["upstream_material_constraint"] = STATUS_UNCERTAIN
        statuses["data_consistency_issue"] = STATUS_UNCERTAIN

    return statuses


def _active_branch(state: Any, statuses: dict[str, str]) -> str | None:
    current_type = getattr(getattr(state, "current_entity", None), "type", None)
    if current_type == "Task":
        for branch in ("delay_cost_symptom", "delayed_order_cost", "order_partially_late_delivered", "data_consistency_issue"):
            if statuses.get(branch) in {STATUS_UNCHECKED, STATUS_CHECKING, STATUS_UNCERTAIN}:
                return branch
        return "finished_item_late_output"
    if current_type == "Order":
        for branch in ("order_coverage_gap", "order_partially_late_delivered", "finished_item_late_output"):
            if statuses.get(branch) in {STATUS_UNCHECKED, STATUS_CHECKING, STATUS_UNCERTAIN}:
                return branch
        return "finished_item_late_output"
    if current_type == "Item":
        for branch in ("finished_item_late_output", "upstream_material_constraint", "machine_constraint", "tool_constraint", "substitution_constraint"):
            if statuses.get(branch) in {STATUS_UNCHECKED, STATUS_CHECKING, STATUS_UNCERTAIN}:
                return branch
        return "machine_constraint"
    if current_type == "Machine":
        return "machine_constraint"
    if current_type == "Tool":
        return "tool_constraint"
    return "delay_cost_symptom"


def _preferred_actions(active_branch: str | None, available: list[str], statuses: dict[str, str]) -> list[dict[str, Any]]:
    if not active_branch:
        return []
    candidates = [name for name in BRANCHES.get(active_branch, {}).get("actions", []) if name in available]
    if not candidates and active_branch == "finished_item_late_output":
        candidates = [name for name in BRANCHES["machine_constraint"]["actions"] if name in available]
    return [
        {
            "action_name": name,
            "branch": active_branch,
            "gaps": ACTION_TO_GAPS.get(name, []),
            "reason": f"checks {active_branch}: {', '.join(ACTION_TO_GAPS.get(name, ['evidence']))}",
        }
        for name in candidates
    ]


def _active_gaps(active_branch: str | None, preferred: list[dict[str, Any]]) -> list[str]:
    gaps: list[str] = []
    for item in preferred:
        for gap in item.get("gaps", []):
            if gap not in gaps:
                gaps.append(gap)
    if gaps:
        return gaps
    if not active_branch:
        return []
    return [f"{active_branch}_evidence"]


def _backtrack_hint(state: Any, active_branch: str | None, preferred: list[dict[str, Any]], unchecked: list[str], uncertain: list[str]) -> dict[str, Any]:
    repeat_count = int(getattr(state, "repeat_block_count", 0) or 0)
    if preferred:
        return {"should_backtrack": False, "reason": ""}
    if repeat_count >= 2:
        return {
            "should_backtrack": True,
            "reason": "same action was blocked repeatedly; move to another entity or sibling cause branch",
            "candidate_branches": uncertain[:3] + unchecked[:3],
        }
    return {
        "should_backtrack": False,
        "reason": "no preferred action on current entity; jump/backtrack if another entity can test the active branch",
        "candidate_branches": uncertain[:3] + unchecked[:3],
    }


def _successful_action_names(state: Any) -> set[str]:
    return {
        str(item.get("action_name"))
        for item in getattr(state, "action_history", []) or []
        if isinstance(item, dict) and item.get("status") == "ok" and item.get("action_name")
    }


def _rejected_action_names(state: Any) -> list[str]:
    return [
        str(item.get("action_name"))
        for item in getattr(state, "action_history", []) or []
        if isinstance(item, dict) and item.get("status") == "rejected" and item.get("action_name")
    ]


def _executed_on_entity(state: Any, entity_id: str | None) -> set[str]:
    if not entity_id:
        return set()
    names: set[str] = set()
    for item in getattr(state, "action_history", []) or []:
        if not isinstance(item, dict) or item.get("status") != "ok":
            continue
        before = item.get("entity_before")
        before_id = before.get("id") if isinstance(before, dict) else None
        if before_id == entity_id and item.get("action_name"):
            names.add(str(item["action_name"]))
    return names


def _current_entity_id(state: Any) -> str | None:
    entity = getattr(state, "current_entity", None)
    return getattr(entity, "id", None) if entity is not None else None


def _action_status(state: Any, action_name: str) -> str | None:
    for item in reversed(getattr(state, "action_history", []) or []):
        if isinstance(item, dict) and item.get("action_name") == action_name:
            return str(item.get("status") or "")
    return None


def _observations_for(state: Any, action_name: str | None = None) -> list[str]:
    observations: list[str] = []
    for item in getattr(state, "action_history", []) or []:
        if not isinstance(item, dict):
            continue
        if action_name and item.get("action_name") != action_name:
            continue
        observation = item.get("observation")
        if observation:
            observations.append(str(observation))
    return observations


def _coverage_gap_zero(state: Any) -> bool:
    text = "\n".join(_observations_for(state, "calculate_order_coverage_gap"))
    return bool(re.search(r"(gap|缺口|缂哄彛)\s*[=:=：]\s*0(?:\.0+)?\b", text, flags=re.IGNORECASE))


def _material_shortage_ruled_out(state: Any) -> bool:
    text = "\n".join(_observations_for(state, "calculate_bom_material_shortage"))
    return any(token in text.lower() for token in ["no shortage", "shortage=0", "未发现", "鏈彂鐜"])


def _substitution_ruled_out(state: Any) -> bool:
    text = "\n".join(
        _observations_for(state, "inspect_item_substitutions")
        + _observations_for(state, "inspect_task_substitution_for_item")
    )
    return any(token in text.lower() for token in ["no data", "not found", "没有", "娌℃湁", "未发现", "鏈彂鐜"])


def _material_evidence_conflict(state: Any) -> bool:
    successful = _successful_action_names(state)
    if "calculate_bom_material_requirements" not in successful or "calculate_bom_material_shortage" not in successful:
        return False
    if not _material_shortage_ruled_out(state):
        return False
    # If logs mention material/inventory after a no-shortage result, keep the branch
    # uncertain so the agent can choose data-consistency or machine/tool checks.
    return "inspect_item_logs" in successful


def parse_action_key(raw_key: str) -> dict[str, Any]:
    try:
        value = json.loads(raw_key)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}
