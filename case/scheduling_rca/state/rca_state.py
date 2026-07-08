"""RCA 状态机核心模型。

RCAState 同时支持推理和前端可视化。SynthesisResult 是最终回答的固定结构。
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ..ontology.action_schemas import EntityRef, EdgeRef, EvidenceRef, ReasoningStep


class RCAState(BaseModel):
    """一次 RCA 会话的完整推理状态。"""

    session_id: str

    task_id: int | None = None
    question: str
    question_intent: str | None = None
    answer_goal: dict[str, Any] = Field(default_factory=dict)
    cause_tree: dict[str, Any] = Field(default_factory=dict)
    graph_id: str | None = None

    current_entity: EntityRef | None = None

    # 当前推理路径栈（支持 backtrack）
    focus_stack: list[EntityRef] = Field(default_factory=list)

    # 已访问图谱节点和边
    visited_entities: dict[str, EntityRef] = Field(default_factory=dict)
    visited_edges: dict[str, EdgeRef] = Field(default_factory=dict)

    # 候选但尚未探索的节点
    frontier_entities: list[EntityRef] = Field(default_factory=list)

    # 已探索完且当前无价值的节点
    exhausted_entities: set[str] = Field(default_factory=set)

    # 证据池
    evidence: dict[str, EvidenceRef] = Field(default_factory=dict)

    # 推理轨迹，用于前端展示
    reasoning_trace: list[ReasoningStep] = Field(default_factory=list)

    # 历史 action
    action_history: list[dict[str, Any]] = Field(default_factory=list)

    # Cross-entity context retained when the agent jumps Order -> Item -> Material.
    active_order_codes: list[str] = Field(default_factory=list)
    active_order_ids: list[str] = Field(default_factory=list)
    material_requirements: list[dict[str, Any]] = Field(default_factory=list)
    executed_action_keys: set[str] = Field(default_factory=set)
    repeat_block_count: int = 0
    last_repeat_action_key: str | None = None

    # 最近 observation，用于限制上下文
    recent_observations: list[str] = Field(default_factory=list)

    # 假设与排除项
    hypotheses: list[dict[str, Any]] = Field(default_factory=list)
    rejected_hypotheses: list[dict[str, Any]] = Field(default_factory=list)

    step_count: int = 0

    @property
    def is_terminal(self) -> bool:
        """state 是否已是终态。子类或 gateway 可以覆盖判断逻辑。"""
        return False


class SynthesisResult(BaseModel):
    """最终回答结果结构 —— 固定四段式输出。"""

    question_understanding: str
    reasoning_process: list[str]
    possible_root_causes: list[dict[str, Any]]
    recommendations: list[str]

    evidence_ids: list[str] = Field(default_factory=list)
    insufficient_evidence: list[str] = Field(default_factory=list)
    excluded_causes: list[dict[str, Any]] = Field(default_factory=list)

    final_answer: str
