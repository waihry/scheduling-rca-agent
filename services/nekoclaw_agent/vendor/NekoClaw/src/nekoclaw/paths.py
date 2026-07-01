from __future__ import annotations

import os
from pathlib import Path


def get_data_home() -> Path:
    raw = os.environ.get("NEKOCLAW_HOME") or os.environ.get("OPENCLAW_MINI_HOME")
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() / ".nekoclaw").resolve()

