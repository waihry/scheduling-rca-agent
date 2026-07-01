from __future__ import annotations

from uuid import uuid4

PROTOCOL_VERSION = 1
TICK_INTERVAL_MS = 30_000
MAX_PAYLOAD_BYTES = 512 * 1024
MAX_BUFFERED_BYTES = int(1.5 * 1024 * 1024)
HANDSHAKE_TIMEOUT_MS = 10_000
REQUEST_TIMEOUT_MS = 60_000

GATEWAY_METHODS = [
    "connect",
    "chat.send",
    "chat.history",
    "sessions.list",
    "sessions.reset",
    "health",
]

GATEWAY_EVENTS = [
    "connect.challenge",
    "tick",
    "agent",
    "chat",
    "shutdown",
]

ERROR_CODES = {
    "INVALID_REQUEST": "INVALID_REQUEST",
    "UNAUTHORIZED": "UNAUTHORIZED",
    "UNAVAILABLE": "UNAVAILABLE",
}


def error_shape(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def is_request_frame(frame: object) -> bool:
    return (
        isinstance(frame, dict)
        and frame.get("type") == "req"
        and isinstance(frame.get("id"), str)
        and isinstance(frame.get("method"), str)
    )


def is_response_frame(frame: object) -> bool:
    return (
        isinstance(frame, dict)
        and frame.get("type") == "res"
        and isinstance(frame.get("id"), str)
        and isinstance(frame.get("ok"), bool)
    )


def is_event_frame(frame: object) -> bool:
    return (
        isinstance(frame, dict)
        and frame.get("type") == "event"
        and isinstance(frame.get("event"), str)
    )


def new_id() -> str:
    return str(uuid4())
