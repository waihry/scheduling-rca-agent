from __future__ import annotations

import hashlib
import json
from typing import Any

from ..actions.schemas import ActionCall


def args_hash(arguments: dict[str, Any]) -> str:
    payload = json.dumps(_cache_arguments(arguments), ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def action_key(call: ActionCall) -> tuple[str, str | None, str]:
    return call.name, call.entity_id, args_hash(call.arguments)


def cache_key(call: ActionCall) -> str:
    name, entity_id, digest = action_key(call)
    return f"{name}|{entity_id or ''}|{digest}"


def _cache_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(arguments or {})
    normalized.pop("force_refresh", None)
    if "task_id" in normalized and normalized["task_id"] is not None:
        normalized["task_id"] = str(normalized["task_id"])
    return normalized
