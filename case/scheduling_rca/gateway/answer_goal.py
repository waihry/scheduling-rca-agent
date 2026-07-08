from __future__ import annotations

from typing import Any

from .cause_tree import build_cause_tree_guidance, deep_rca_missing_branches


Goal = dict[str, Any]


def infer_answer_goal(question: str, *, initial_entity_type: str | None = None) -> Goal:
    text = (question or "").strip()
    lower = text.lower()

    target_entity_types = _target_entity_types(text, lower, initial_entity_type)
    goal_type = _goal_type(text, lower)
    required_depth = _required_depth(goal_type, text, lower)

    required_outputs = _required_outputs(goal_type, target_entity_types)
    if goal_type == "causal_explanation" and required_depth == "deep":
        required_outputs = [*required_outputs, "actionable_recommendations"]

    return {
        "goal_type": goal_type,
        "required_depth": required_depth,
        "target_entity_types": target_entity_types,
        "required_outputs": required_outputs,
        "optional_outputs": _optional_outputs(goal_type),
        "stop_criteria": _stop_criteria(goal_type, required_depth),
        "exploration_policy": _exploration_policy(goal_type, required_depth),
    }


def build_goal_guidance(state: Any, available_actions: list[Any]) -> dict[str, Any]:
    goal = _state_goal(state)
    executed = _executed_action_names(state)
    current_type = state.current_entity.type if getattr(state, "current_entity", None) else None
    available_names = [getattr(action, "name", "") for action in available_actions]
    cause_tree_summary = build_cause_tree_guidance(state, available_names)
    ranked = _rank_actions(goal, current_type, available_names, executed, state, cause_tree_summary)
    stop = evaluate_goal_completion(state, available_names=available_names, cause_tree_summary=cause_tree_summary)
    return {
        "answer_goal": goal,
        "cause_tree_summary": cause_tree_summary,
        "action_guidance": {
            "principle": (
                "Choose the action with the highest expected information gain for the current answer goal. "
                "Do not follow a fixed path; avoid repeating actions already executed on the same entity."
            ),
            "prioritized_actions": ranked[:6],
            "preferred_actions_on_current_entity": cause_tree_summary.get("preferred_actions_on_current_entity", []),
            "active_cause_branch": cause_tree_summary.get("active_branch"),
            "active_gaps": cause_tree_summary.get("active_gaps", []),
            "deprioritize": _deprioritized_actions(available_names, executed),
            "jump_policy": _jump_policy(goal),
        },
        "stop_guidance": stop,
    }


def evaluate_goal_completion(
    state: Any,
    *,
    available_names: list[str] | None = None,
    cause_tree_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    goal = _state_goal(state)
    goal_type = str(goal.get("goal_type") or "causal_explanation")
    depth = str(goal.get("required_depth") or "medium")
    executed = _executed_action_names(state)
    evidence_count = len(getattr(state, "evidence", {}) or {})
    step_count = int(getattr(state, "step_count", 0) or 0)
    available_names = available_names or []

    missing: list[str] = []
    can_synthesize = False

    if goal_type == "enumeration":
        if not _has_any(executed, _LIST_ACTIONS):
            missing.append("target entity list or filtering action")
        if evidence_count == 0:
            missing.append("evidence for the returned list")
        can_synthesize = not missing and step_count >= 1

    elif goal_type == "verification":
        if not _has_any(executed, _PHENOMENON_ACTIONS):
            missing.append("evidence that supports or rejects the requested hypothesis")
        if evidence_count == 0:
            missing.append("direct evidence")
        can_synthesize = not missing and step_count >= 1

    elif goal_type == "recommendation":
        if not _has_any(executed, _PHENOMENON_ACTIONS):
            missing.append("confirmed business impact")
        if not _has_any(executed, _CAUSE_ACTIONS):
            missing.append("actionable cause evidence")
        can_synthesize = not missing and evidence_count >= 2

    elif goal_type == "aggregation":
        if not _has_any(executed, _LIST_ACTIONS):
            missing.append("affected entity set")
        if not _has_any(executed, _CAUSE_ACTIONS):
            missing.append("representative cause evidence")
        can_synthesize = not missing and evidence_count >= 2

    else:
        if not _has_any(executed, _PHENOMENON_ACTIONS):
            missing.append("confirmed symptom or impact")
        if not _has_any(executed, _CAUSE_ACTIONS):
            missing.append("direct cause evidence")
        if depth == "deep" and not _has_any(executed, _DEEP_CAUSE_ACTIONS):
            missing.append("major alternative cause check or deep evidence")
        if depth == "deep" and cause_tree_summary:
            for branch in deep_rca_missing_branches(cause_tree_summary):
                missing.append(f"cause branch not resolved: {branch}")
        if depth == "deep" and _has_unverified_machine_or_tool_clue(state, executed):
            missing.append("machine/tool clue observed but not verified with machine or tool actions")
        can_synthesize = not missing and evidence_count >= 2

    if _all_available_actions_executed(available_names, executed) and evidence_count > 0 and not missing:
        can_synthesize = True
        if missing:
            missing = [f"not fully proven: {item}" for item in missing]

    return {
        "can_synthesize": can_synthesize,
        "goal_completion": 1.0 if can_synthesize else max(0.1, min(0.85, step_count / 8)),
        "missing_required_outputs": missing,
        "reason": _completion_reason(goal_type, depth, can_synthesize, missing),
        "continue_if": _continue_if(goal_type, depth),
        "stop_when": goal.get("stop_criteria", []),
        "cause_tree_summary": cause_tree_summary or {},
    }


def _goal_type(text: str, lower: str) -> str:
    if _contains(text, ["怎么办", "如何处理", "怎么处理", "建议", "优先", "怎么降低"]) or any(
        token in lower for token in ["recommend", "what should", "how to reduce"]
    ):
        return "recommendation"
    if _contains(text, ["是否", "是不是", "有没有", "是否因为", "是否与"]) or any(
        token in lower for token in ["whether", "is it", "verify"]
    ):
        return "verification"
    if _contains(text, ["有哪些", "哪些", "列出", "列表", "多少", "几个"]) or any(
        token in lower for token in ["list", "which", "how many"]
    ):
        return "enumeration"
    if _contains(text, ["主要原因", "总体", "汇总", "分布", "主要由什么", "这些"]) or any(
        token in lower for token in ["main causes", "overall", "distribution"]
    ):
        return "aggregation"
    if _contains(text, ["为什么", "原因", "根因", "导致", "为何", "怎么造成"]) or any(
        token in lower for token in ["why", "root cause", "cause"]
    ):
        return "causal_explanation"
    return "causal_explanation"


def _required_depth(goal_type: str, text: str, lower: str) -> str:
    if goal_type == "enumeration":
        return "shallow"
    if goal_type == "verification":
        return "medium"
    if goal_type in {"recommendation", "aggregation"}:
        return "medium"
    if _contains(text, ["根因", "深层", "完整原因", "证据链"]) or any(
        token in lower for token in ["root cause", "full chain", "deep"]
    ):
        return "deep"
    return "deep" if goal_type == "causal_explanation" else "medium"


def _target_entity_types(text: str, lower: str, initial_entity_type: str | None) -> list[str]:
    targets: list[str] = []
    checks = [
        ("Order", ["订单", "交付", "欠交"], ["order", "delivery"]),
        ("Item", ["物料", "材料", "原料", "BOM"], ["item", "material", "bom"]),
        ("Machine", ["设备", "机器", "产线"], ["machine", "resource"]),
        ("Tool", ["工装", "模具"], ["tool"]),
        ("Task", ["任务", "排程"], ["task", "schedule"]),
    ]
    for entity_type, cn_tokens, en_tokens in checks:
        if _contains(text, cn_tokens) or any(token in lower for token in en_tokens):
            targets.append(entity_type)
    if not targets and initial_entity_type:
        targets.append(initial_entity_type)
    return targets or ["Task"]


def _required_outputs(goal_type: str, targets: list[str]) -> list[str]:
    if goal_type == "enumeration":
        return ["entity_list", "filtering_evidence", "key_metrics"]
    if goal_type == "verification":
        return ["hypothesis_supported_or_rejected", "direct_evidence"]
    if goal_type == "aggregation":
        return ["affected_entities", "cause_groups", "impact_metrics"]
    if goal_type == "recommendation":
        return ["confirmed_impact", "actionable_causes", "priority_basis"]
    return ["confirmed_symptom", "direct_cause", "supporting_evidence", "cause_chain"]


def _optional_outputs(goal_type: str) -> list[str]:
    if goal_type == "enumeration":
        return ["short_reason_summary"]
    if goal_type == "verification":
        return ["alternative_explanations"]
    if goal_type == "recommendation":
        return ["next_checks", "remediation_steps"]
    return ["excluded_causes", "next_checks"]


def _stop_criteria(goal_type: str, depth: str) -> list[str]:
    if goal_type == "enumeration":
        return [
            "The requested entity list is found or proven empty.",
            "Each listed item has filtering evidence and key metrics.",
            "Do not drill into root causes unless the user asked why.",
        ]
    if goal_type == "verification":
        return [
            "The stated hypothesis is supported or rejected by direct evidence.",
            "Remaining unknowns would not change the support/reject conclusion.",
        ]
    if goal_type == "aggregation":
        return [
            "The main affected entities are covered.",
            "Cause groups and impact metrics are sufficient for a summary.",
            "Representative evidence exists; every entity need not be fully deep-dived.",
        ]
    if goal_type == "recommendation":
        return [
            "Business impact and actionable causes are both evidenced.",
            "Recommended priorities can be compared using collected metrics.",
        ]
    criteria = [
        "The symptom is confirmed.",
        "A direct cause is supported by evidence.",
        "The cause chain links the target entity to the symptom.",
    ]
    if depth == "deep":
        criteria.append("Major alternative causes are checked, ruled out, or explicitly marked missing.")
        criteria.append("Actionable optimization recommendations are generated after the RCA evidence chain is closed.")
    return criteria


def _exploration_policy(goal_type: str, depth: str) -> str:
    if goal_type == "enumeration":
        return "Prefer broad list/filter actions; avoid per-entity deep RCA unless needed to answer the list."
    if goal_type == "verification":
        return "Stay close to the stated hypothesis; collect enough evidence to support or reject it."
    if goal_type == "aggregation":
        return "Cover high-impact entities first, then group causes; do not deep-dive every entity."
    if goal_type == "recommendation":
        return "Collect impact and actionability evidence; prefer actions that make priorities comparable."
    if depth == "deep":
        return "Build an evidence chain and check major alternatives before synthesis."
    return "Find a direct evidence-supported cause without exhaustive exploration."


def _rank_actions(
    goal: Goal,
    current_type: str | None,
    available: list[str],
    executed: set[str],
    state: Any,
    cause_tree_summary: dict[str, Any],
) -> list[dict[str, Any]]:
    goal_type = str(goal.get("goal_type") or "")
    depth = str(goal.get("required_depth") or "")
    priorities = _priority_table(goal_type, depth, current_type)
    ranked: list[dict[str, Any]] = []
    preferred_names = [
        str(item.get("action_name"))
        for item in cause_tree_summary.get("preferred_actions_on_current_entity", [])
        if isinstance(item, dict) and item.get("action_name")
    ]
    for name in available:
        if name in executed:
            continue
        score = priorities.get(name, 10)
        if name in preferred_names:
            score = min(score, 1)
        ranked.append({
            "action_name": name,
            "priority": _priority_label(score),
            "branch": cause_tree_summary.get("active_branch"),
            "reason": _action_reason(name, goal_type, depth),
        })
    ranked.sort(key=lambda item: {"high": 0, "medium": 1, "low": 2}.get(str(item["priority"]), 3))
    return ranked


def _priority_table(goal_type: str, depth: str, current_type: str | None) -> dict[str, int]:
    base: dict[str, int] = {}
    if current_type == "Task":
        if goal_type == "enumeration":
            base.update({
                "list_delay_cost_orders": 1,
                "list_late_delivery_orders": 1,
                "list_uncovered_orders": 1,
                "list_related_orders": 2,
                "inspect_cost_profile": 2,
            })
        else:
            base.update({
                "inspect_cost_profile": 1,
                "list_delay_cost_orders": 1,
                "list_late_delivery_orders": 2,
                "list_uncovered_orders": 2,
                "list_task_substitution_relations": 3,
                "inspect_task_logs": 4,
            })
    elif current_type == "Order":
        base.update({
            "inspect_order_delay_cost": 1,
            "inspect_order_deliveries": 1,
            "calculate_order_coverage_gap": 2,
            "inspect_order_demand": 2,
            "rank_order_items": 3,
        })
        if goal_type == "enumeration":
            base["inspect_order_demand"] = 4
    elif current_type == "Item":
        base.update({
            "inspect_item_inventory": 1,
            "calculate_bom_material_shortage": 1,
            "calculate_bom_material_requirements": 2,
            "inspect_item_bom_materials": 2,
            "inspect_item_production": 3,
            "inspect_item_substitutions": 3,
            "inspect_task_substitution_for_item": 3,
            "inspect_item_resources": 4,
            "inspect_item_logs": 5,
        })
    elif current_type == "Machine":
        base.update({
            "inspect_machine_production_sequence": 1,
            "inspect_machine_load": 2,
            "inspect_machine_calendar": 3,
            "inspect_machine_item_switches": 3,
            "inspect_machine_tool_switches": 4,
        })
    return base


def _action_reason(name: str, goal_type: str, depth: str) -> str:
    reasons = {
        "inspect_cost_profile": "Confirms the cost symptom and dominant cost driver.",
        "list_delay_cost_orders": "Finds orders directly tied to delay cost.",
        "list_late_delivery_orders": "Finds orders with late-delivery evidence.",
        "list_uncovered_orders": "Finds orders whose demand is not covered by delivery.",
        "inspect_order_delay_cost": "Checks the direct delay-cost formula for one order.",
        "inspect_order_deliveries": "Confirms late quantity and delay days.",
        "calculate_order_coverage_gap": "Quantifies demand versus delivery gap.",
        "inspect_order_demand": "Reveals demanded items for drilling into material or production causes.",
        "inspect_item_inventory": "Checks whether inventory can explain shortage.",
        "inspect_item_bom_materials": "Expands finished item to BOM materials.",
        "calculate_bom_material_requirements": "Computes upstream material demand.",
        "calculate_bom_material_shortage": "Tests whether material shortage remains after stock and substitutes.",
        "inspect_item_production": "Checks production output and producing machines.",
        "inspect_item_resources": "Checks whether machine/tool resources could block production.",
        "inspect_machine_production_sequence": "Verifies production sequence and output on a machine.",
    }
    return reasons.get(name) or f"Potentially useful for the {goal_type} goal at {depth} depth."


def _deprioritized_actions(available: list[str], executed: set[str]) -> list[dict[str, str]]:
    return [
        {"action_name": name, "reason": "Already executed in this session; repeat only with new arguments or forceful reason."}
        for name in available
        if name in executed
    ]


def _jump_policy(goal: Goal) -> str:
    if goal.get("goal_type") == "enumeration":
        return "Jump only if a listed entity must be inspected to complete requested fields."
    return "Jump to the discovered Order, Item, Machine, or Tool that best explains the current open evidence gap."


def _completion_reason(goal_type: str, depth: str, can_synthesize: bool, missing: list[str]) -> str:
    if can_synthesize:
        return f"The current evidence is sufficient for a {goal_type} answer at {depth} depth."
    return "Still missing: " + "; ".join(missing or ["goal-specific evidence"])


def _continue_if(goal_type: str, depth: str) -> list[str]:
    if goal_type == "enumeration":
        return ["No list action has been executed.", "The returned list lacks filtering evidence."]
    if goal_type == "verification":
        return ["The stated hypothesis is neither supported nor rejected yet."]
    if goal_type == "aggregation":
        return ["Affected entities are known but cause groups are not evidenced."]
    if goal_type == "recommendation":
        return ["Impact exists but no actionable cause or priority basis is known."]
    items = ["The symptom is not confirmed.", "No direct cause evidence exists."]
    if depth == "deep":
        items.append("Major alternative causes have not been checked or marked unavailable.")
    return items


def _state_goal(state: Any) -> Goal:
    goal = getattr(state, "answer_goal", None)
    if isinstance(goal, dict) and goal:
        return goal
    return infer_answer_goal(
        getattr(state, "question", ""),
        initial_entity_type=getattr(getattr(state, "current_entity", None), "type", None),
    )


def _executed_action_names(state: Any) -> set[str]:
    names: set[str] = set()
    for item in getattr(state, "action_history", []) or []:
        if isinstance(item, dict) and item.get("action_name"):
            names.add(str(item["action_name"]))
    return names


def _has_any(executed: set[str], names: set[str]) -> bool:
    return bool(executed.intersection(names))


def _all_available_actions_executed(available_names: list[str], executed: set[str]) -> bool:
    return bool(available_names) and all(name in executed for name in available_names)


def _has_unverified_machine_or_tool_clue(state: Any, executed: set[str]) -> bool:
    text_parts: list[str] = []
    for item in getattr(state, "action_history", []) or []:
        if not isinstance(item, dict):
            continue
        observation = item.get("observation")
        if observation:
            text_parts.append(str(observation))
    for evidence in (getattr(state, "evidence", {}) or {}).values():
        facts = getattr(evidence, "facts", {}) or {}
        for key in ("log_text", "trigger_reason", "remark", "source_text"):
            value = facts.get(key)
            if isinstance(value, str):
                text_parts.append(value)
    text = "\n".join(text_parts)
    if not text:
        return False

    has_machine_clue = "machine_" in text or "机器" in text or "设备" in text
    has_tool_clue = "tool_" in text or "工装" in text or "切换" in text
    if not (has_machine_clue or has_tool_clue):
        return False

    machine_verified = _has_any(executed, _MACHINE_VERIFY_ACTIONS)
    tool_verified = _has_any(executed, _TOOL_VERIFY_ACTIONS)
    if has_tool_clue:
        return not tool_verified
    return not machine_verified


def _contains(text: str, tokens: list[str]) -> bool:
    return any(token in text for token in tokens)


def _priority_label(score: int) -> str:
    if score <= 1:
        return "high"
    if score <= 3:
        return "medium"
    return "low"


_LIST_ACTIONS = {
    "list_related_orders",
    "list_delay_cost_orders",
    "list_late_delivery_orders",
    "list_uncovered_orders",
    "list_task_delivery_relations",
}

_PHENOMENON_ACTIONS = {
    "inspect_cost_profile",
    "list_delay_cost_orders",
    "list_late_delivery_orders",
    "inspect_order_delay_cost",
    "inspect_order_deliveries",
    "calculate_order_coverage_gap",
}

_CAUSE_ACTIONS = {
    "calculate_order_coverage_gap",
    "inspect_order_demand",
    "rank_order_items",
    "inspect_item_inventory",
    "inspect_item_bom_materials",
    "calculate_bom_material_requirements",
    "calculate_bom_material_shortage",
    "inspect_item_substitutions",
    "inspect_task_substitution_for_item",
    "inspect_item_production",
    "inspect_item_resources",
    "inspect_machine_production_sequence",
    "inspect_machine_load",
    "inspect_tool_availability",
    "inspect_task_logs",
    "inspect_item_logs",
}

_DEEP_CAUSE_ACTIONS = {
    "inspect_item_bom_materials",
    "calculate_bom_material_requirements",
    "calculate_bom_material_shortage",
    "inspect_item_substitutions",
    "inspect_task_substitution_for_item",
    "inspect_item_production",
    "inspect_item_resources",
    "inspect_machine_production_sequence",
    "inspect_machine_load",
    "inspect_machine_item_switches",
    "inspect_machine_tool_switches",
    "inspect_tool_usage",
    "inspect_tool_availability",
    "inspect_task_logs",
    "inspect_item_logs",
}

_MACHINE_VERIFY_ACTIONS = {
    "inspect_machine_production_sequence",
    "inspect_machine_load",
    "inspect_machine_calendar",
    "inspect_machine_item_switches",
}

_TOOL_VERIFY_ACTIONS = {
    "inspect_machine_tool_switches",
    "inspect_tool_usage",
    "inspect_tool_availability",
}
