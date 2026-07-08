from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


ActionStatus = Literal["ok", "no_data", "failed", "rejected", "cached"]


class StructuredFact(BaseModel):
    key: str
    subject: str
    value: Any
    unit: str | None = None
    source_action: str | None = None
    source_step: int | None = None
    confidence: Literal["confirmed", "inferred", "diagnostic"] = "confirmed"
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvidenceItem(BaseModel):
    id: str
    type: str
    summary: str
    source_step: int | None = None
    source_action: str | None = None
    supports: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class FrontierEntity(BaseModel):
    id: str
    type: str
    reason: str
    discovered_by: str | None = None
    explored: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)


class ActionSpec(BaseModel):
    name: str
    description: str
    applicable_entity_types: list[str] = Field(default_factory=list)
    required_inputs: list[str] = Field(default_factory=list)
    optional_inputs: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)
    returns: list[str] = Field(default_factory=list)
    possible_next_entity_types: list[str] = Field(default_factory=list)


class ActionCall(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    entity_id: str | None = None


class ActionResult(BaseModel):
    action_name: str
    status: ActionStatus
    observation: str
    facts: list[StructuredFact] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    next_entities: list[FrontierEntity] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)
