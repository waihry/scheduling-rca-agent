from __future__ import annotations

from pathlib import Path
import os


def load_env_file(dir_path: str | Path | None = None) -> Path | None:
    base_dir = Path(dir_path or Path.cwd())
    env_path = base_dir / ".env"
    if not env_path.exists():
        return None

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        eq_index = line.find("=")
        if eq_index == -1:
            continue
        key = line[:eq_index].strip()
        value = line[eq_index + 1 :].strip().strip("\"'")
        if key and key not in os.environ:
            os.environ[key] = value
    return env_path
