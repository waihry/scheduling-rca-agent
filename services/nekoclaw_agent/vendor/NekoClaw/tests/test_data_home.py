from __future__ import annotations

from argparse import Namespace
from pathlib import Path

from nekoclaw.cli import _runtime_options
from nekoclaw.memory import MemoryManager
from nekoclaw.paths import get_data_home
from nekoclaw.session import SessionManager


def test_get_data_home_uses_env(monkeypatch) -> None:
    monkeypatch.setenv("NEKOCLAW_HOME", "/tmp/nekoclaw-home")
    assert get_data_home() == Path("/tmp/nekoclaw-home")


def test_runtime_options_default_dirs_use_data_home(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("NEKOCLAW_HOME", str(tmp_path / "data-home"))
    monkeypatch.setenv("NEKOCLAW_MODEL", "gpt-test")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    args = Namespace(
        provider=None,
        model=None,
        base_url=None,
        api_key=None,
        agent=None,
        workspace=str(tmp_path / "workspace"),
        session_dir=None,
        memory_dir=None,
        skills_dir=None,
        reasoning=None,
        no_memory=False,
        no_skills=False,
    )
    options = _runtime_options(args)
    assert options.session_dir == (tmp_path / "data-home" / "sessions")
    assert options.memory_dir == (tmp_path / "data-home" / "memory")


def test_session_and_memory_manager_defaults_use_data_home(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("NEKOCLAW_HOME", str(tmp_path / "data-home"))
    assert SessionManager().base_dir == (tmp_path / "data-home" / "sessions")
    assert MemoryManager().base_dir == (tmp_path / "data-home" / "memory")


def test_runtime_options_migrates_legacy_workspace_data(monkeypatch, tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    legacy_sessions = workspace / ".nekoclaw" / "sessions"
    legacy_sessions.mkdir(parents=True, exist_ok=True)
    (legacy_sessions / "agent%3Amain%3Alegacy.jsonl").write_text("legacy", encoding="utf-8")

    monkeypatch.setenv("NEKOCLAW_HOME", str(tmp_path / "data-home"))
    monkeypatch.setenv("NEKOCLAW_MODEL", "gpt-test")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    args = Namespace(
        provider=None,
        model=None,
        base_url=None,
        api_key=None,
        agent=None,
        workspace=str(workspace),
        session_dir=None,
        memory_dir=None,
        skills_dir=None,
        reasoning=None,
        no_memory=False,
        no_skills=False,
    )
    _runtime_options(args)

    migrated = tmp_path / "data-home" / "sessions" / "agent%3Amain%3Alegacy.jsonl"
    assert migrated.exists()
    assert migrated.read_text(encoding="utf-8") == "legacy"
