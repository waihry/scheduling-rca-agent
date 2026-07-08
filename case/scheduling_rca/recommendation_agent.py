"""Evidence-driven recommendation generation for deep scheduling RCA.

This module is intentionally deterministic. The RCA agent discovers and closes
the cause chain; this recommendation agent only expands confirmed evidence into
actionable scheduling suggestions with bounded follow-up queries.
"""

from __future__ import annotations

import re
from typing import Any


def should_generate_recommendations(state: Any) -> bool:
    goal = getattr(state, "answer_goal", {}) or {}
    if not isinstance(goal, dict):
        return False
    goal_type = str(goal.get("goal_type") or "")
    depth = str(goal.get("required_depth") or "")
    return goal_type == "recommendation" or (goal_type == "causal_explanation" and depth == "deep")


class RecommendationAgent:
    def __init__(self, sql_executor: Any | None = None) -> None:
        self.sql_executor = sql_executor

    def enhance_synthesis(self, state: Any, payload: dict[str, Any]) -> dict[str, Any]:
        if not should_generate_recommendations(state):
            return payload

        facts = payload.get("report_facts")
        if not isinstance(facts, dict):
            return payload

        structured = self.build_recommendations(state, facts, payload.get("possible_root_causes") or [])
        if not structured:
            return payload

        recommendation_lines = [self._format_recommendation(item) for item in structured]
        existing = [str(item) for item in payload.get("recommendations") or [] if item]
        payload["recommendations"] = recommendation_lines or existing
        payload["structured_recommendations"] = structured
        payload["recommendation_evidence"] = self._collect_recommendation_evidence(structured)
        final_answer = str(payload.get("final_answer") or "")
        payload["final_answer"] = self._replace_recommendation_section(final_answer, payload["recommendations"])
        return payload

    def build_recommendations(
        self,
        state: Any,
        facts: dict[str, Any],
        root_causes: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        recommendations: list[dict[str, Any]] = []
        recommendations.extend(self._material_recommendations(state, facts))
        if facts.get("material_shortages"):
            recommendations.extend(self._machine_recommendations(state, facts))
        return recommendations[:4]

    def _material_recommendations(self, state: Any, facts: dict[str, Any]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        shortages = facts.get("material_shortages") or []
        if not isinstance(shortages, list):
            return result

        late_quantity = _safe_float(facts.get("late_quantity"))
        delay_days = _safe_float(facts.get("delay_days"))
        backlog_cost = _safe_float(facts.get("backlog_cost"))
        delay_cost = _safe_float(facts.get("task_delay_cost"))
        order_code = str(facts.get("order_code") or "相关订单")

        for shortage in shortages:
            if not isinstance(shortage, dict):
                continue
            material = shortage.get("material_item_code") or shortage.get("item_code")
            substitute = shortage.get("substitute_item_code")
            finished_item = shortage.get("finished_item_code") or _first_item_code(facts.get("key_items"))
            shortage_qty = _safe_float(shortage.get("shortage_quantity"))
            substitute_qty = _safe_float(shortage.get("substitute_available_quantity"))
            required_qty = _safe_float(shortage.get("required_quantity") or shortage.get("material_required_quantity"))
            inventory_qty = _safe_float(shortage.get("inventory_quantity"))
            if not material and not substitute:
                continue

            substitute_inventory = self._item_inventory(substitute)
            material_supply = self._item_supply(getattr(state, "task_id", None), material)
            substitute_supply = self._item_supply(getattr(state, "task_id", None), substitute)
            logs = self._substitution_logs(getattr(state, "task_id", None), material, substitute)

            covered_qty = min_non_null(late_quantity, shortage_qty) or shortage_qty or late_quantity
            avoidable_cost = _estimated_cost(covered_qty, delay_days, backlog_cost, delay_cost)

            evidence = [
                _kv("material", material),
                _kv("required", required_qty),
                _kv("inventory", inventory_qty),
                _kv("substitute", substitute),
                _kv("substitute_available", substitute_qty),
                _kv("remaining_shortage", shortage_qty),
            ]
            if substitute_inventory is not None:
                evidence.append(_kv("substitute_inventory_query", substitute_inventory))
            if material_supply:
                evidence.append(_kv("material_task_output", material_supply.get("task_produced_quantity")))
            if substitute_supply:
                evidence.append(_kv("substitute_task_output", substitute_supply.get("task_produced_quantity")))
            evidence = [item for item in evidence if item]

            action_parts = []
            if substitute:
                action_parts.append(f"锁定替代料 {substitute} 的已确认可用量")
            if shortage_qty and shortage_qty > 0:
                action_parts.append(f"补齐主料 {material} 的剩余缺口 {_fmt(shortage_qty)}")
            if not action_parts:
                action_parts.append(f"复核主料 {material} 的库存与替代执行记录")

            result.append({
                "type": "material_substitution_and_supply",
                "priority": "high",
                "title": f"优先补齐 {material or substitute} 的投料缺口",
                "target_entities": _compact_list([material, substitute, finished_item, order_code]),
                "action": "；".join(action_parts) + f"，优先保障订单 {order_code} 的到期前生产。",
                "expected_impact": {
                    "covered_quantity_upper_bound": covered_qty,
                    "avoidable_delay_cost_upper_bound": avoidable_cost,
                    "basis": "min(late_quantity, remaining_shortage) * delay_days * backlog_cost",
                },
                "risk": self._material_risk(shortage_qty, substitute_qty, logs),
                "evidence": evidence,
                "query_evidence": {
                    "material_supply": material_supply,
                    "substitute_supply": substitute_supply,
                    "substitution_logs": logs[:3],
                },
            })
        return result

    def _machine_recommendations(self, state: Any, facts: dict[str, Any]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        item_code = _first_item_code(facts.get("key_items"))
        for shortage in facts.get("material_shortages") or []:
            if isinstance(shortage, dict) and shortage.get("finished_item_code"):
                item_code = str(shortage["finished_item_code"])
                break
        if not item_code:
            return result

        task_id = getattr(state, "task_id", None)
        resources = self._item_resources(item_code)
        machine_codes = _split_codes(resources.get("machine_codes") if resources else None)
        if not machine_codes:
            machine_codes = [str(code) for code in facts.get("machine_sequences") or [] if code]
        if not machine_codes:
            return result

        loads = [row for code in machine_codes if (row := self._machine_load(task_id, code))]
        best = self._least_loaded_machine(loads)
        production_rows = self._item_production(task_id, item_code)
        late_quantity = _safe_float(facts.get("late_quantity"))
        delay_days = _safe_float(facts.get("delay_days"))
        backlog_cost = _safe_float(facts.get("backlog_cost"))
        avoidable_cost = _estimated_cost(late_quantity, delay_days, backlog_cost, _safe_float(facts.get("task_delay_cost")))

        if best:
            load_ratio = _safe_float(best.get("load_ratio"))
            action = (
                f"物料补齐后，将 {item_code} 的到期前产出优先排到负载较低的设备 {best.get('machine_code')}，"
                "并把同订单相关批次前移到低优先级批次之前。"
            )
            risk = "需要复核被后移批次的延期成本，避免把当前订单的延期成本转移到更高价值订单。"
            evidence = [
                _kv("item", item_code),
                _kv("candidate_machine", best.get("machine_code")),
                _kv("load_ratio", f"{load_ratio:.1%}" if load_ratio is not None else None),
                _kv("candidate_machines", ",".join(machine_codes)),
            ]
        else:
            action = f"物料补齐后，复核 {item_code} 的可生产设备 {', '.join(machine_codes)}，选择可用窗口最早的设备前移生产。"
            risk = "当前缺少设备负载查询结果，建议先补查设备日历和负载后再执行调整。"
            evidence = [_kv("item", item_code), _kv("candidate_machines", ",".join(machine_codes))]

        result.append({
            "type": "machine_reschedule_after_material_fix",
            "priority": "medium",
            "title": f"物料补齐后前移 {item_code} 的生产顺序",
            "target_entities": _compact_list([item_code, *(machine_codes[:3])]),
            "action": action,
            "expected_impact": {
                "covered_quantity_upper_bound": late_quantity,
                "avoidable_delay_cost_upper_bound": avoidable_cost,
                "basis": "late_quantity * delay_days * backlog_cost",
            },
            "risk": risk,
            "evidence": [item for item in evidence if item],
            "query_evidence": {
                "item_resources": resources,
                "machine_loads": loads[:5],
                "item_production": production_rows[:5],
            },
        })
        return result

    def _review_plan_recommendation(self, facts: dict[str, Any], root_causes: list[dict[str, Any]]) -> dict[str, Any]:
        order_code = str(facts.get("order_code") or "相关订单")
        return {
            "type": "manual_schedule_review",
            "priority": "medium",
            "title": "基于已闭合根因复核排程调整方案",
            "target_entities": _compact_list([order_code]),
            "action": "当前根因证据已形成，但缺少可量化的物料或设备调整候选；建议先补查受影响物料、替代料和生产设备后再执行排程调整。",
            "expected_impact": {
                "avoidable_delay_cost_upper_bound": _safe_float(facts.get("task_delay_cost")),
                "basis": "current task delay_cost",
            },
            "risk": "缺少调整候选证据时直接重排可能引入新的订单延期。",
            "evidence": [
                str(root_causes[0].get("title") or "root cause"),
                _kv("delay_cost", facts.get("task_delay_cost")),
            ],
            "query_evidence": {},
        }

    def _item_inventory(self, item_code: Any) -> float | None:
        if not item_code:
            return None
        rows = self._execute("item.get_inventory", {"item_code": str(item_code)})
        if not rows:
            return None
        return _safe_float(rows[0].get("inventory_quantity"))

    def _item_supply(self, task_id: Any, item_code: Any) -> dict[str, Any]:
        if not task_id or not item_code:
            return {}
        rows = self._execute(
            "item.get_supply",
            {"task_id": task_id, "baseline_task_id": task_id, "item_code": str(item_code)},
        )
        return dict(rows[0]) if rows else {}

    def _substitution_logs(self, task_id: Any, material: Any, substitute: Any) -> list[dict[str, Any]]:
        if not task_id:
            return []
        rows: list[dict[str, Any]] = []
        for code in _compact_list([material, substitute]):
            rows.extend(self._execute("item.get_task_substitution_logs", {"task_id": task_id, "item_code": code}))
        return _dedupe_rows(rows)

    def _item_resources(self, item_code: Any) -> dict[str, Any]:
        if not item_code:
            return {}
        rows = self._execute("item.get_resources", {"item_code": str(item_code)})
        return dict(rows[0]) if rows else {}

    def _item_production(self, task_id: Any, item_code: Any) -> list[dict[str, Any]]:
        if not task_id or not item_code:
            return []
        return self._execute("item.get_production", {"task_id": task_id, "item_code": str(item_code)})

    def _machine_load(self, task_id: Any, machine_code: Any) -> dict[str, Any]:
        if not task_id or not machine_code:
            return {}
        rows = self._execute("machine.get_load", {"task_id": task_id, "machine_code": str(machine_code)})
        if not rows:
            return {}
        row = dict(rows[0])
        capacity = _safe_float(row.get("capacity"))
        total = _safe_float(row.get("total_production") or row.get("total_produced"))
        active_days = _safe_float(row.get("active_days"))
        if row.get("load_ratio") is None and capacity and active_days:
            row["load_ratio"] = (total or 0.0) / max(capacity * active_days, 1.0)
        return row

    def _execute(self, binding_name: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        if self.sql_executor is None:
            return []
        try:
            rows = self.sql_executor.execute_binding(binding_name, params)
        except Exception:
            return []
        return [dict(row) for row in rows or [] if isinstance(row, dict)]

    @staticmethod
    def _least_loaded_machine(loads: list[dict[str, Any]]) -> dict[str, Any]:
        candidates = [row for row in loads if row.get("machine_code")]
        if not candidates:
            return {}
        return min(candidates, key=lambda row: _safe_float(row.get("load_ratio"), 1.0) or 1.0)

    @staticmethod
    def _material_risk(shortage_qty: float | None, substitute_qty: float | None, logs: list[dict[str, Any]]) -> str:
        if logs:
            return "替代触发日志已存在，调整前需要确认这些替代料是否已被其它订单或批次占用。"
        if shortage_qty and shortage_qty > 0 and not substitute_qty:
            return "当前未查询到可用替代量，单纯更换替代料不足以闭合缺口，需要同步补货或提前上游产出。"
        if shortage_qty and shortage_qty > 0:
            return "替代后仍存在剩余缺口，建议把替代料分配和上游补货作为组合方案执行。"
        return "需要复核替代料质量、工艺兼容性和被影响订单优先级。"

    @staticmethod
    def _collect_recommendation_evidence(recommendations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        evidence: list[dict[str, Any]] = []
        for item in recommendations:
            query_evidence = item.get("query_evidence")
            if isinstance(query_evidence, dict):
                evidence.append({"type": item.get("type"), "query_evidence": query_evidence})
        return evidence

    @staticmethod
    def _format_recommendation(item: dict[str, Any]) -> str:
        impact = item.get("expected_impact") if isinstance(item.get("expected_impact"), dict) else {}
        avoidable = impact.get("avoidable_delay_cost_upper_bound")
        covered = impact.get("covered_quantity_upper_bound")
        impact_parts = []
        if covered is not None:
            impact_parts.append(f"可覆盖数量上限约 {_fmt(covered)}")
        if avoidable is not None:
            impact_parts.append(f"可避免延期成本上限约 {_fmt(avoidable)}")
        impact_text = "；".join(impact_parts) if impact_parts else "影响需要补充产能/优先级数据后估算"
        evidence = "，".join(str(v) for v in item.get("evidence") or [] if v)
        return (
            f"{item.get('title')}：{item.get('action')} "
            f"预期影响：{impact_text}。"
            f"风险：{item.get('risk')} "
            f"依据：{evidence}。"
        )

    @staticmethod
    def _replace_recommendation_section(final_answer: str, recommendations: list[str]) -> str:
        if not recommendations:
            return final_answer
        section = "## 处理建议\n\n" + "\n".join(
            f"{index}. {line}" for index, line in enumerate(recommendations, 1)
        ) + "\n"
        if "## 处理建议" not in final_answer:
            return final_answer.rstrip() + "\n\n" + section
        prefix = final_answer.split("## 处理建议", 1)[0].rstrip()
        return prefix + "\n\n" + section


def _safe_float(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number


def _fmt(value: Any) -> str:
    number = _safe_float(value)
    if number is None:
        return "-"
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _kv(key: str, value: Any) -> str:
    if value in (None, "", []):
        return ""
    return f"{key}={_fmt(value) if isinstance(value, (int, float)) else value}"


def _estimated_cost(quantity: Any, delay_days: Any, backlog_cost: Any, fallback: Any = None) -> float | None:
    qty = _safe_float(quantity)
    days = _safe_float(delay_days)
    cost = _safe_float(backlog_cost)
    if qty is not None and days is not None and cost is not None:
        return qty * days * cost
    return _safe_float(fallback)


def min_non_null(*values: Any) -> float | None:
    numbers = [_safe_float(value) for value in values]
    numbers = [value for value in numbers if value is not None]
    return min(numbers) if numbers else None


def _first_item_code(items: Any) -> str | None:
    if not isinstance(items, list):
        return None
    for item in items:
        if isinstance(item, dict) and item.get("item_code"):
            return str(item["item_code"])
    return None


def _split_codes(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if item]
    if not value:
        return []
    return [part for part in re.split(r"[,;，；\s]+", str(value)) if part]


def _compact_list(values: list[Any]) -> list[str]:
    result: list[str] = []
    for value in values:
        if value in (None, "", []):
            continue
        text = str(value)
        if text not in result:
            result.append(text)
    return result


def _dedupe_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        key = str(row.get("id") or row)
        if key in seen:
            continue
        seen.add(key)
        result.append(row)
    return result
