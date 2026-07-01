from __future__ import annotations

import os
from pathlib import Path

from nekoclaw.config.env import load_env_file


def test_load_env_file_sets_missing_values_without_overriding(tmp_path: Path, monkeypatch) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text("FOO=from-file\nBAR='quoted value'\n", encoding="utf-8")
    monkeypatch.setenv("FOO", "from-env")
    monkeypatch.delenv("BAR", raising=False)

    loaded = load_env_file(tmp_path)

    assert loaded == env_path
    assert os.environ["FOO"] == "from-env"
    assert os.environ["BAR"] == "quoted value"
