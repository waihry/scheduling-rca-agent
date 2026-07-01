"""证据存储：evidence 的增删查和去重。"""

from __future__ import annotations

from ..ontology.action_schemas import EvidenceRef
from .rca_state import RCAState


def add_evidence(state: RCAState, evidence: EvidenceRef) -> None:
    """添加一条证据（按 id 去重）。"""
    if evidence.id not in state.evidence:
        state.evidence[evidence.id] = evidence


def add_evidence_batch(state: RCAState, evidence_list: list[EvidenceRef]) -> None:
    """批量添加证据。"""
    for ev in evidence_list:
        add_evidence(state, ev)


def get_evidence(state: RCAState, evidence_id: str) -> EvidenceRef | None:
    return state.evidence.get(evidence_id)


def get_all_evidence_ids(state: RCAState) -> list[str]:
    return list(state.evidence.keys())


def get_evidence_by_type(state: RCAState, evidence_type: str) -> list[EvidenceRef]:
    return [ev for ev in state.evidence.values() if ev.evidence_type == evidence_type]


def get_evidence_for_entity(state: RCAState, entity_id: str) -> list[EvidenceRef]:
    """获取与某实体关联的所有证据。"""
    return [ev for ev in state.evidence.values() if entity_id in ev.entity_ids]


def get_evidence_for_edge(state: RCAState, edge_id: str) -> list[EvidenceRef]:
    """获取与某边关联的所有证据。"""
    return [ev for ev in state.evidence.values() if edge_id in ev.edge_ids]


def has_sufficient_evidence(state: RCAState, min_count: int = 1) -> bool:
    """是否有足够的证据支持分析。"""
    return len(state.evidence) >= min_count


def get_evidence_summary(state: RCAState) -> list[dict]:
    """获取所有证据的简要摘要（用于上下文限制）。"""
    return [
        {
            "id": ev.id,
            "type": ev.evidence_type,
            "description": ev.description,
            "confidence": ev.confidence,
        }
        for ev in state.evidence.values()
    ]
