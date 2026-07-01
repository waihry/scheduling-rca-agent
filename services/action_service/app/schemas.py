from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class BuildGraphRequest(BaseModel):
    task_id: int = Field(..., description="Scheduling task id.")
    order_code: str | None = Field(None, description="Optional original order code.")


class QueryGraphRequest(BaseModel):
    task_id: int = Field(..., description="Scheduling task id.")
    order_code: str | None = Field(None, description="Optional original order code.")


class GraphNode(BaseModel):
    id: str
    type: str
    label: str
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    source: str
    relation: str
    target: str
    properties: dict[str, Any] = Field(default_factory=dict)


class Evidence(BaseModel):
    id: str
    text: str
    source: str
    properties: dict[str, Any] = Field(default_factory=dict)


class BuildGraphResponse(BaseModel):
    graph_id: str
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    evidence: list[Evidence]
    summary: dict[str, Any]


class EvidencePath(BaseModel):
    path_type: str
    node_ids: list[str]
    relation_names: list[str]
    explanation: str
    facts: dict[str, Any] = Field(default_factory=dict)


class QueryGraphResponse(BaseModel):
    graph_id: str
    paths: list[EvidencePath]
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    summary: dict[str, Any]


class AnalyzeQuestionRequest(BaseModel):
    question: str = Field(..., description="User question for root cause analysis.")
    task_id: int = Field(..., description="Scheduling task id.")
    order_code: str | None = Field(None, description="Optional original order code.")


class AgentStep(BaseModel):
    step: int
    from_state: str | None = None
    to_state: str | None = None
    thought: str
    action: str
    tool_description: str | None = None
    action_input: dict[str, Any] = Field(default_factory=dict)
    status: str | None = None
    observation: str
    facts: dict[str, Any] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    recommended_followups: list[str] = Field(default_factory=list)
    next_decision: str | None = None
    context_snapshot: dict[str, Any] = Field(default_factory=dict)


class AnalyzeQuestionResponse(BaseModel):
    session_id: str | None = None
    graph_id: str
    state: str | None = None
    answer: str
    steps: list[AgentStep]
    evidence_paths: list[EvidencePath]
    nodes: list[dict[str, Any]]
    edges: list[dict[str, Any]]
    context: dict[str, Any] = Field(default_factory=dict)
    summary: dict[str, Any]


class StartRcaSessionRequest(BaseModel):
    question: str = Field(..., description="User question for root cause analysis.")
    task_id: int = Field(..., description="Scheduling task id.")
    order_code: str | None = Field(None, description="Optional original order code.")


class RcaSessionResponse(BaseModel):
    session_id: str
    graph_id: str
    state: str
    is_terminal: bool
    next_actions: list[str] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)
    steps: list[dict[str, Any]] = Field(default_factory=list)
    answer: str = ""


class RunRcaToolRequest(BaseModel):
    session_id: str
    action: str | None = Field(None, description="Optional action name. If omitted, run the state machine's next action.")
