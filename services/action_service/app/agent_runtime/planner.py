from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from ..actions.registry import ActionRegistry
from ..actions.schemas import ActionCall
from ..llm import LlmClient
from ..llm.json_guard import parse_json_object
from .prompts import PLANNER_SYSTEM_PROMPT, planner_user_prompt
from .schemas import PlannerDecision, RcaSessionState


class PlannerError(RuntimeError):
    pass


class LlmActionPlanner:
    def __init__(self, llm: LlmClient, registry: ActionRegistry) -> None:
        self.llm = llm
        self.registry = registry

    def decide(self, state: RcaSessionState) -> PlannerDecision:
        catalog = self._available_catalog(state)
        raw = self.llm.chat_json(
            system=PLANNER_SYSTEM_PROMPT,
            user=planner_user_prompt(catalog, state),
            temperature=0.0,
        )
        payload = parse_json_object(raw)
        try:
            decision = PlannerDecision.model_validate(payload)
        except ValidationError as exc:
            raise PlannerError(f"Invalid planner decision: {exc}") from exc

        if decision.answer_sufficient:
            return decision
        if decision.next_action is None:
            raise PlannerError("Planner must return next_action when answer_sufficient=false.")
        if not self.registry.has_action(decision.next_action.name):
            raise PlannerError(f"Planner selected unknown action: {decision.next_action.name}")
        return decision

    def _available_catalog(self, state: RcaSessionState) -> list[dict[str, Any]]:
        current_entity_ids = {entity.id for entity in state.current_entities}
        if not current_entity_ids:
            current_entity_ids = {f"task:{state.task_id}"}
        executed_on_current = {
            record.action_name
            for record in state.executed_actions
            if record.entity_id in current_entity_ids
        }
        return [
            spec
            for spec in self.registry.catalog()
            if spec.get("name") not in executed_on_current
        ]


def hydrate_action_call(call: ActionCall, state: RcaSessionState) -> ActionCall:
    arguments: dict[str, Any] = dict(call.arguments or {})

    arguments["task_id"] = str(state.task_id)

    entity_id = call.entity_id
    if not entity_id and state.current_entities:
        entity_id = state.current_entities[0].id

    if entity_id:
        if entity_id.startswith("order:") and "order_code" not in arguments:
            arguments["order_code"] = entity_id.split(":", 1)[1]
        if entity_id.startswith("item:") and "item_code" not in arguments:
            arguments["item_code"] = entity_id.split(":", 1)[1]

    return ActionCall(name=call.name, entity_id=entity_id, arguments=arguments)
