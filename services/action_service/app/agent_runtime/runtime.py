from __future__ import annotations

from uuid import uuid4

from ..actions.registry import ActionRegistry
from ..actions.schemas import ActionCall, FrontierEntity
from ..graph_builder import OrderDelayGraphBuilder
from ..llm import LlmClient
from .answer import AnswerGenerator, fallback_answer
from .dedupe import args_hash, cache_key
from .memory import apply_action_result, memory_summary, update_answer_sufficiency, update_open_questions
from .planner import LlmActionPlanner, hydrate_action_call
from .schemas import (
    AgentRunResponse,
    CreateSessionRequest,
    FailedActionRecord,
    PlannerDecision,
    RcaSessionState,
    RuntimeStep,
)
from .session_store import InMemorySessionStore


class LlmActionAgentRuntime:
    def __init__(self, registry: ActionRegistry, llm: LlmClient | None = None) -> None:
        self.registry = registry
        self.llm = llm or LlmClient()
        self.planner = LlmActionPlanner(self.llm, registry)
        self.answer_generator = AnswerGenerator(self.llm)
        self.sessions = InMemorySessionStore()

    def create_session(self, request: CreateSessionRequest) -> RcaSessionState:
        task_id = str(request.task_id)
        graph_id = OrderDelayGraphBuilder.graph_id(task_id, None)
        session_id = f"llm-rca-{uuid4().hex[:12]}"
        task_entity = FrontierEntity(
            id=f"task:{task_id}",
            type="Task",
            reason="User supplied task_id as the start entity.",
            metadata={"task_id": task_id},
        )
        state = RcaSessionState(
            session_id=session_id,
            question=request.question,
            task_id=task_id,
            graph_id=graph_id,
            status="CREATED",
            current_entities=[task_entity],
            frontier_entities=[task_entity],
            open_questions=[request.question],
        )
        if request.order_code:
            state.frontier_entities.append(
                FrontierEntity(
                    id=f"order:{request.order_code}",
                    type="Order",
                    reason="User supplied order_code as an initial entity.",
                    metadata={"order_code": request.order_code},
                )
            )
        self.sessions.save(state)
        return state

    def get_session(self, session_id: str) -> RcaSessionState:
        return self.sessions.get(session_id)

    def run(self, session_id: str, max_steps: int = 15) -> AgentRunResponse:
        state = self.sessions.get(session_id)
        state.status = "RUNNING"
        for _ in range(max_steps):
            try:
                decision = self.planner.decide(state)
            except Exception as exc:
                state.status = "FAILED"
                state.failed_actions.append(
                    FailedActionRecord(
                        action_name="llm_planner",
                        entity_id=None,
                        args_hash=args_hash({}),
                        reason=str(exc),
                        step=state.step_count,
                    )
                )
                state.answer = fallback_answer(state) + f"\n\nLLM planner error: {exc}"
                self.sessions.save(state)
                return self._response(state)

            update_open_questions(state, decision.open_questions)
            update_answer_sufficiency(state, decision.answer_sufficient, decision.reason)

            if decision.answer_sufficient:
                state.status = "COMPLETED"
                state.answer = self.answer_generator.generate(state)
                state.steps.append(
                    RuntimeStep(
                        step=state.step_count + 1,
                        decision=decision,
                        action_result=None,
                        memory_summary=memory_summary(state),
                    )
                )
                self.sessions.save(state)
                return self._response(state)

            if decision.next_action is None:
                state.status = "FAILED"
                state.answer = fallback_answer(state) + "\n\nPlanner did not return a next action."
                self.sessions.save(state)
                return self._response(state)

            call = hydrate_action_call(decision.next_action, state)
            cached = self._cached_result(state, call)
            if cached is not None:
                state.repeat_count += 1
                state.debug_trace.append(cached)
                self.sessions.save(state)
                if state.repeat_count >= 2:
                    return self._force_partial_answer_after_repeats(state)
                continue

            result = self.registry.execute(call, state)
            apply_action_result(state, call, result)
            state.repeat_count = 0
            if call.entity_id:
                self._mark_current_entity(state, call.entity_id)
            state.steps.append(
                RuntimeStep(
                    step=state.step_count,
                    decision=decision.model_copy(update={"next_action": call}),
                    action_result=result.model_dump(),
                    memory_summary=memory_summary(state),
                )
            )
            self.sessions.save(state)

        state.status = "MAX_STEPS_REACHED"
        state.answer = self.answer_generator.generate(state) if state.evidence_store else fallback_answer(state)
        self.sessions.save(state)
        return self._response(state)

    def run_once(self, request: CreateSessionRequest) -> AgentRunResponse:
        state = self.create_session(request)
        return self.run(state.session_id, max_steps=max(1, request.max_steps))

    def _cached_result(self, state: RcaSessionState, call: ActionCall) -> dict[str, object] | None:
        if call.arguments.get("force_refresh") is True:
            return None
        cached = state.action_cache.get(cache_key(call))
        if cached is None:
            return None
        cached_result = dict(cached)
        cached_result["event"] = "cached_action_reused"
        cached_result["message"] = f"已复用第 {cached.get('cached_from_step')} 步的查询结果。"
        cached_result["requested_action"] = call.model_dump()
        cached_result["suggested_next_actions"] = self._suggested_next_actions(state, call)
        return cached_result

    def _suggested_next_actions(self, state: RcaSessionState, repeated_call: ActionCall) -> list[dict[str, object]]:
        executed_names = {
            record.action_name
            for record in state.executed_actions
            if record.entity_id == repeated_call.entity_id
        }
        suggestions: list[dict[str, object]] = []
        for spec in self.registry.catalog():
            if spec["name"] in executed_names:
                continue
            suggestions.append(
                {
                    "name": spec["name"],
                    "description": spec.get("description"),
                    "applicable_entity_types": spec.get("applicable_entity_types", []),
                    "returns": spec.get("returns", []),
                }
            )
        return suggestions[:8]

    def _force_partial_answer_after_repeats(self, state: RcaSessionState) -> AgentRunResponse:
        try:
            decision = self.planner.decide(state)
        except Exception as exc:
            decision = PlannerDecision(
                answer_sufficient=False,
                reason=f"连续重复调用后无法完成充分性判断：{exc}",
                next_action=None,
                open_questions=state.open_questions,
            )

        update_open_questions(state, decision.open_questions)
        update_answer_sufficiency(state, decision.answer_sufficient, decision.reason)
        state.debug_trace.append(
            {
                "event": "forced_answer_sufficiency_after_repeats",
                "repeat_count": state.repeat_count,
                "decision": decision.model_dump(),
            }
        )

        if decision.answer_sufficient:
            state.status = "COMPLETED"
            state.answer = self.answer_generator.generate(state)
        else:
            state.status = "MAX_STEPS_REACHED"
            state.debug_trace.append(
                {
                    "event": "partial_answer_after_repeats",
                    "message": "连续重复调用后停止继续检索，改为基于已沉淀证据生成阶段性根因结论。",
                    "missing_information": state.open_questions[:8],
                    "reason": decision.reason,
                }
            )
            generated = self.answer_generator.generate(state)
            state.answer = (
                "连续重复调用已触发停止。以下结论基于当前已经查询到的知识图谱证据生成，"
                "属于阶段性根因分析；未查到的信息会在结尾单独列出。\n\n"
                f"{generated}"
            )

        self.sessions.save(state)
        return self._response(state)

    def _mark_current_entity(self, state: RcaSessionState, entity_id: str) -> None:
        for entity in state.frontier_entities:
            if entity.id == entity_id:
                entity.explored = True
                state.current_entities = [entity]
                return

    def _response(self, state: RcaSessionState) -> AgentRunResponse:
        return AgentRunResponse(
            session_id=state.session_id,
            graph_id=state.graph_id,
            status=state.status,
            answer=state.answer,
            state=state,
            action_catalog=self.registry.catalog(),
            summary={
                "task_id": state.task_id,
                "step_count": state.step_count,
                "known_fact_count": len(state.known_facts),
                "evidence_count": len(state.evidence_store),
                "frontier_entity_count": len(state.frontier_entities),
                "executed_action_count": len(state.executed_actions),
                "failed_action_count": len(state.failed_actions),
                "answer_sufficient": state.answer_sufficiency.answer_sufficient,
            },
        )
