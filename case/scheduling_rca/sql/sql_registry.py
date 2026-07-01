"""SQL 层 — binding 注册与参数校验。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class SqlRegistry:
    """SQL binding 注册表。从 JSON 文件加载 binding。"""

    def __init__(self, bindings_path: Path) -> None:
        self._path = bindings_path
        self._bindings: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        with open(self._path, "r", encoding="utf-8") as fp:
            data = json.load(fp)
        self._bindings = data.get("bindings", {})

    def get_sql(self, name: str) -> str:
        """获取 binding 的 SQL 文本。"""
        binding = self._bindings.get(name)
        if not binding:
            raise KeyError(f"unknown sql binding: {name}")
        lines = binding.get("sql_lines") or []
        return "\n".join(lines)

    def get_params(self, name: str) -> list[str]:
        """获取 binding 的参数列表。"""
        binding = self._bindings.get(name)
        if not binding:
            raise KeyError(f"unknown sql binding: {name}")
        return list(binding.get("params") or [])

    def get_description(self, name: str) -> str:
        binding = self._bindings.get(name)
        if not binding:
            raise KeyError(f"unknown sql binding: {name}")
        return binding.get("description", "")

    def list_bindings(self) -> list[str]:
        return list(self._bindings.keys())

    def binding_exists(self, name: str) -> bool:
        return name in self._bindings
