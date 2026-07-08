"""统一数据模型：实体引用、关系边引用、证据引用、Action 规格、Action 结果、推理步骤。

所有 action handler 和 gateway 组件都使用这些模型作为输入输出契约。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


# ── 核心引用模型 ──────────────────────────────────────────────


class EntityRef(BaseModel):
    """实体节点引用，用于状态机、前端图谱和 action 输入输出。"""

    id: str
    type: str
    label: str | None = None
    key: dict[str, Any] = Field(default_factory=dict)
    summary: dict[str, Any] = Field(default_factory=dict)

    # 前端可视化信息
    visual: dict[str, Any] = Field(default_factory=dict)


class EdgeRef(BaseModel):
    """关系边引用。必须保存关系属性。"""

    id: str | None = None
    source: str
    relation: str
    target: str
    properties: dict[str, Any] = Field(default_factory=dict)

    source_table: str | None = None
    source_row_id: str | None = None

    evidence_ids: list[str] = Field(default_factory=list)
    action_name: str | None = None

    # 前端可视化信息
    visual: dict[str, Any] = Field(default_factory=dict)


class EvidenceRef(BaseModel):
    """所有证据统一封装为 EvidenceRef。"""

    id: str
    evidence_type: Literal["node", "edge", "sql_row", "summary", "anomaly"]
    description: str

    source: str | None = None
    source_table: str | None = None
    source_row_id: str | None = None

    entity_ids: list[str] = Field(default_factory=list)
    edge_ids: list[str] = Field(default_factory=list)

    facts: dict[str, Any] = Field(default_factory=dict)
    confidence: float | None = None


# ── Action 模型 ────────────────────────────────────────────────


class ActionSpec(BaseModel):
    """描述某个实体 action 的元数据。"""

    name: str
    label: str
    description: str
    entity_type: str

    input_schema: dict[str, Any] = Field(default_factory=dict)
    returns: list[str] = Field(default_factory=list)
    next_entity_types: list[str] = Field(default_factory=list)

    risk_level: Literal["safe", "diagnostic", "expensive"] = "safe"


class ActionResult(BaseModel):
    """所有 action handler 必须返回的统一结构。"""

    action_name: str
    status: Literal["ok", "no_data", "inconsistent", "rejected", "error"]
    observation: str

    new_entities: list[EntityRef] = Field(default_factory=list)
    new_edges: list[EdgeRef] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)

    anomaly_labels: list[dict[str, Any]] = Field(default_factory=list)
    possible_hypotheses: list[dict[str, Any]] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)

    recommended_focus: list[EntityRef] = Field(default_factory=list)
    recommended_followups: list[str] = Field(default_factory=list)
    decision_hints: list[dict[str, Any]] = Field(default_factory=list)


# ── 推理步骤 ──────────────────────────────────────────────────


class ReasoningStep(BaseModel):
    """用于前端展示每一步推理过程。"""

    step_id: int
    action_name: str

    entity_before: EntityRef | None = None
    entity_after: EntityRef | None = None

    observation: str

    added_entity_ids: list[str] = Field(default_factory=list)
    added_edge_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)

    selected_next_entity_ids: list[str] = Field(default_factory=list)
    available_action_names: list[str] = Field(default_factory=list)

    status: Literal["ok", "no_data", "inconsistent", "rejected", "error"]

    reasoning_note: str | None = None
    timestamp: str | None = None
