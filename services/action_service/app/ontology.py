from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class OntologyRepository:
    def __init__(self, resources_path: Path, sql_path: Path) -> None:
        self.resources_path = resources_path
        self.sql_path = sql_path
        self.resources = self._load_json(resources_path)
        self.sql_bindings = self._load_json(sql_path)

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        with path.open("r", encoding="utf-8") as fp:
            return json.load(fp)

    def list_actions(self) -> dict[str, Any]:
        return self.resources.get("actions", {})

    def binding_sql(self, name: str) -> str:
        binding = self.sql_bindings.get("bindings", {}).get(name)
        if not binding:
            raise KeyError(f"unknown sql binding: {name}")
        return "\n".join(binding.get("sql_lines") or [])

    def binding_params(self, name: str) -> list[str]:
        binding = self.sql_bindings.get("bindings", {}).get(name)
        if not binding:
            raise KeyError(f"unknown sql binding: {name}")
        return list(binding.get("params") or [])
