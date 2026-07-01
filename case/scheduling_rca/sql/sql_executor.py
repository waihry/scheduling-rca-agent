"""SQL 执行器。

通过 SqlRegistry 获取预定义 SQL，通过 SQLiteRepository 执行。
结果转为 EvidenceRef。
"""

from __future__ import annotations

from typing import Any

from .sql_registry import SqlRegistry
from ..ontology.action_schemas import EvidenceRef
from ..graph.evidence_projection import evidence_ref


class SqlExecutor:
    """SQL 执行器：只执行预注册的 binding，LLM 不能动态生成 SQL。"""

    def __init__(self, registry: SqlRegistry, sqlite_repo: Any) -> None:
        """sqlite_repo: SQLiteRepository 实例（来自 action_service）。"""
        self._registry = registry
        self._repo = sqlite_repo

    def execute_binding(self, binding_name: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """执行指定的 SQL binding。"""
        sql = self._registry.get_sql(binding_name)
        return self._repo.execute_sql(sql, params or {})

    def execute_with_evidence(
        self,
        binding_name: str,
        params: dict[str, Any] | None = None,
        *,
        evidence_prefix: str = "sql",
        description: str | None = None,
    ) -> tuple[list[dict[str, Any]], list[EvidenceRef]]:
        """执行 SQL binding 并将结果转为 EvidenceRef。"""
        rows = self.execute_binding(binding_name, params or {})
        evidence_list: list[EvidenceRef] = []

        for i, row in enumerate(rows):
            row_id = row.get("id") or row.get("source_row_id") or str(i)
            ev = evidence_ref(
                evidence_type="sql_row",
                description=description or self._registry.get_description(binding_name),
                evidence_id=f"evidence:{evidence_prefix}:{binding_name}:{row_id}",
                source=f"sql:{binding_name}",
                source_table=row.get("source_table"),
                source_row_id=str(row.get("source_row_id", row.get("id", ""))),
                facts=dict(row),
            )
            evidence_list.append(ev)

        return rows, evidence_list

    def execute_raw(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """仅用于诊断 — 不允许 LLM 调用。"""
        return self._repo.execute_sql(sql, params or {})
