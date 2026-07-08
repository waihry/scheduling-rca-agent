from __future__ import annotations

from ..actions.schemas import ActionCall, ActionResult, EvidenceItem, FrontierEntity, StructuredFact
from .dedupe import args_hash, cache_key
from .schemas import AnswerSufficiency, ExecutedActionRecord, FailedActionRecord, RcaSessionState


def apply_action_result(state: RcaSessionState, call: ActionCall, result: ActionResult) -> None:
    state.step_count += 1
    step = state.step_count

    if result.status in {"ok", "no_data"}:
        state.executed_actions.append(
            ExecutedActionRecord(
                action_name=call.name,
                entity_id=call.entity_id,
                args_hash=args_hash(call.arguments),
                step=step,
                cache_key=cache_key(call),
            )
        )
    else:
        state.failed_actions.append(
            FailedActionRecord(
                action_name=call.name,
                entity_id=call.entity_id,
                args_hash=args_hash(call.arguments),
                reason=result.observation,
                step=step,
            )
        )

    for fact in result.facts:
        _upsert_fact(state, fact.model_copy(update={"source_action": result.action_name, "source_step": step}))

    for evidence in result.evidence:
        _upsert_evidence(
            state,
            evidence.model_copy(update={"source_action": result.action_name, "source_step": step}),
        )

    for entity in result.next_entities:
        _upsert_frontier(state, entity.model_copy(update={"discovered_by": result.action_name}))

    if result.status in {"ok", "no_data"}:
        state.action_cache[cache_key(call)] = {
            "status": "cached",
            "cached_from_step": step,
            "action_name": result.action_name,
            "entity_id": call.entity_id,
            "arguments": call.arguments,
            "observation": result.observation,
            "facts": [
                fact.model_copy(update={"source_action": result.action_name, "source_step": step}).model_dump()
                for fact in result.facts
            ],
            "evidence": [
                item.model_copy(update={"source_action": result.action_name, "source_step": step}).model_dump()
                for item in result.evidence
            ],
            "next_entities": [entity.model_dump() for entity in result.next_entities],
            "raw": result.raw,
        }


def update_open_questions(state: RcaSessionState, open_questions: list[str]) -> None:
    state.open_questions = [item for item in open_questions if item]


def update_answer_sufficiency(state: RcaSessionState, answer_sufficient: bool, reason: str) -> None:
    state.answer_sufficiency = AnswerSufficiency(answer_sufficient=answer_sufficient, reason=reason)


def memory_summary(state: RcaSessionState) -> dict[str, int | bool | str]:
    return {
        "known_facts": len(state.known_facts),
        "evidence": len(state.evidence_store),
        "frontier_entities": len(state.frontier_entities),
        "executed_actions": len(state.executed_actions),
        "failed_actions": len(state.failed_actions),
        "answer_sufficient": state.answer_sufficiency.answer_sufficient,
    }


def _upsert_fact(state: RcaSessionState, fact: StructuredFact) -> None:
    for index, existing in enumerate(state.known_facts):
        if existing.key == fact.key and existing.subject == fact.subject:
            state.known_facts[index] = fact
            return
    state.known_facts.append(fact)


def _upsert_evidence(state: RcaSessionState, evidence: EvidenceItem) -> None:
    for index, existing in enumerate(state.evidence_store):
        if existing.id == evidence.id:
            state.evidence_store[index] = evidence
            return
    state.evidence_store.append(evidence)


def _upsert_frontier(state: RcaSessionState, entity: FrontierEntity) -> None:
    if any(existing.id == entity.id for existing in state.current_entities):
        return
    for index, existing in enumerate(state.frontier_entities):
        if existing.id == entity.id:
            state.frontier_entities[index] = entity
            return
    state.frontier_entities.append(entity)
