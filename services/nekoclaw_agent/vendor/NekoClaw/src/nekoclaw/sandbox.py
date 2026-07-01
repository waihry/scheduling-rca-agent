from __future__ import annotations

from pathlib import Path


def resolve_workspace_path(workspace_dir: str | Path, file_path: str | Path) -> Path:
    root = Path(workspace_dir).resolve()
    candidate = Path(file_path)
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve(strict=False)
    resolved.relative_to(root)
    return resolved
