from __future__ import annotations

from .schemas import RcaSessionState


class InMemorySessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, RcaSessionState] = {}

    def save(self, state: RcaSessionState) -> None:
        self._sessions[state.session_id] = state

    def get(self, session_id: str) -> RcaSessionState:
        if session_id not in self._sessions:
            raise KeyError(f"unknown RCA session: {session_id}")
        return self._sessions[session_id]
