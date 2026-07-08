from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..actions.schemas import ActionCall, EvidenceItem, FrontierEntity, StructuredFact


SessionStatus = Literal["CREATED", "RUNNING", "COMPLETED", "FAILED", "MAX_STEPS_REACHED"]


class CreateSessionRequest(BaseModel):
    question: str
    task_id: int | str
    order_code: str | None = None
    max_steps: int = 15


class ExecutedActionRecord(BaseModel):
    action_name: str
    entity_id: str | None = None
    args_hash: str
    step: int
    cache_key: str | None = None


class FailedActionRecord(BaseModel):
    action_name: str
    entity_id: str | None = None
    args_hash: str
    reason: str
    step: int | None = None


class AnswerSufficiency(BaseModel):
    answer_sufficient: bool = False
    reason: str = ""


class PlannerDecision(BaseModel):
    answer_sufficient: bool
    reason: str
    next_action: ActionCall | None = None
    open_questions: list[str] = Field(default_factory=list)


class RuntimeStep(BaseModel):
    step: int
    decision: PlannerDecision
    action_result: dict[str, Any] | None = None
    memory_summary: dict[str, Any] = Field(default_factory=dict)
    debug_trace: list[dict[str, Any]] = Field(default_factory=list)


class RcaSessionState(BaseModel):
    session_id: str
    question: str
    task_id: str
    graph_id: str
    status: SessionStatus = "CREATED"
    step_count: int = 0
    current_entities: list[FrontierEntity] = Field(default_factory=list)
    known_facts: list[StructuredFact] = Field(default_factory=list)
    evidence_store: list[EvidenceItem] = Field(default_factory=list)
    frontier_entities: list[FrontierEntity] = Field(default_factory=list)
    executed_actions: list[ExecutedActionRecord] = Field(default_factory=list)
    failed_actions: list[FailedActionRecord] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    answer_sufficiency: AnswerSufficiency = Field(default_factory=AnswerSufficiency)
    steps: list[RuntimeStep] = Field(default_factory=list)
    debug_trace: list[dict[str, Any]] = Field(default_factory=list)
    action_cache: dict[str, dict[str, Any]] = Field(default_factory=dict)
    repeat_count: int = 0
    answer: str = ""


class AgentRunResponse(BaseModel):
    session_id: str
    graph_id: str
    status: SessionStatus
    answer: str
    state: RcaSessionState
    action_catalog: list[dict[str, Any]] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)
