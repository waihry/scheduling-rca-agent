from __future__ import annotations

from pathlib import Path

import pytest

from nekoclaw.session import Message, SessionManager


@pytest.mark.asyncio
async def test_session_persists_only_after_first_assistant(tmp_path: Path) -> None:
    sessions = SessionManager(tmp_path)
    session_key = "agent:main:demo"
    file_path = tmp_path / "agent%3Amain%3Ademo.jsonl"

    user = Message(role="user", content="hello", timestamp=1)
    assistant = Message(role="assistant", content="world", timestamp=2)

    await sessions.append(session_key, user)
    assert not file_path.exists()

    await sessions.append(session_key, assistant)
    assert file_path.exists()

    history = await sessions.load(session_key)
    assert history == [user, assistant]
    assert await sessions.list() == [session_key]

    await sessions.clear(session_key)
    assert not file_path.exists()
