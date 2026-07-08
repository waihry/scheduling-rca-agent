from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from .ontology import OntologyRepository


class SQLiteRepository:
    def __init__(self, db_path: Path, ontology: OntologyRepository) -> None:
        self.db_path = db_path
        self.ontology = ontology

    def _connect(self) -> sqlite3.Connection:
        # Keep the demo DB read-only, but do not use immutable=1: recent
        # injected demo rows may still live in the SQLite WAL file.
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def execute_binding(self, binding_name: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        sql = self.ontology.binding_sql(binding_name)
        with self._connect() as conn:
            rows = conn.execute(sql, params or {}).fetchall()
        return [dict(row) for row in rows]

    def fetch_task_cost(self, task_id: int) -> dict[str, Any] | None:
        rows = self.execute_binding("profile_task_costs")
        for row in rows:
            if int(row["task_id"]) == int(task_id):
                return row
        return None

    def fetch_cost_results(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_cost_result ORDER BY task_id, id")

    def fetch_order_lines(self, task_id: int, order_code: str) -> list[dict[str, Any]]:
        return self.execute_binding(
            "rank_shortage_items",
            {"task_id": task_id, "order_code": order_code},
        )

    def fetch_item_supply(self, task_id: int, item_code: str, baseline_task_id: int | None = None) -> dict[str, Any]:
        rows = self.execute_binding(
            "inspect_item_supply",
            {
                "task_id": task_id,
                "baseline_task_id": baseline_task_id,
                "item_code": item_code,
            },
        )
        return rows[0] if rows else {}

    def fetch_item_resources(self, item_code: str) -> dict[str, Any]:
        rows = self.execute_binding("inspect_item_resources", {"item_code": item_code})
        return rows[0] if rows else {}

    def fetch_item_logs(self, task_id: int, item_code: str | None) -> list[dict[str, Any]]:
        return self.execute_binding(
            "inspect_business_log",
            {"task_id": task_id, "item_code": item_code},
        )

    def fetch_item_production_by_resource(self, task_id: int, item_code: str) -> list[dict[str, Any]]:
        return self.execute_binding(
            "inspect_production_by_resource",
            {"task_id": task_id, "item_code": item_code},
        )

    def fetch_shortages(self, task_id: int, order_code: str | None = None) -> list[dict[str, Any]]:
        return self.execute_binding(
            "detect_order_shortage",
            {"task_id": task_id, "order_code": order_code},
        )

    def fetch_late_deliveries(self, task_id: int, order_code: str | None = None) -> list[dict[str, Any]]:
        return self.execute_binding(
            "detect_late_delivery",
            {"task_id": task_id, "order_code": order_code},
        )

    def execute_sql(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(sql, params or {}).fetchall()
        return [dict(row) for row in rows]

    def fetch_task(self, task_id: int) -> dict[str, Any] | None:
        rows = self.execute_sql("SELECT * FROM algorithm_task WHERE task_id = :task_id", {"task_id": task_id})
        return rows[0] if rows else None

    def fetch_order_headers(self) -> list[dict[str, Any]]:
        return self.execute_sql(
            """
            SELECT
              order_code,
              lot,
              MAX(last_due_date) AS last_due_date,
              MAX(priority) AS priority,
              MAX(allow_backlog) AS allow_backlog,
              SUM(quantity) AS order_quantity,
              COUNT(*) AS line_count
            FROM biz_order
            GROUP BY order_code, lot
            ORDER BY order_code
            """
        )

    def fetch_order_rows(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_order ORDER BY order_code, item_code")

    def fetch_task_delivery_rows(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql(
            "SELECT * FROM biz_order_delivery_result WHERE task_id = :task_id ORDER BY order_code, item_code, id",
            {"task_id": task_id},
        )

    def fetch_task_production_rows(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql(
            "SELECT * FROM biz_machine_production_result WHERE task_id = :task_id ORDER BY item_code, machine_code, id",
            {"task_id": task_id},
        )

    def fetch_task_production_aggregate(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql(
            """
            SELECT
              task_id,
              item_code,
              machine_code,
              tool_code,
              SUM(amount) AS produced_quantity,
              COUNT(*) AS production_rows,
              MIN(day) AS first_day_raw,
              MAX(day) AS last_day_raw,
              MIN(datetime(day / 1000, 'unixepoch')) AS first_day_utc,
              MAX(datetime(day / 1000, 'unixepoch')) AS last_day_utc
            FROM biz_machine_production_result
            WHERE task_id = :task_id
            GROUP BY task_id, item_code, machine_code, tool_code
            ORDER BY item_code, machine_code, tool_code
            """,
            {"task_id": task_id},
        )

    def fetch_items(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_item ORDER BY item_code")

    def fetch_inventory_aggregate(self) -> list[dict[str, Any]]:
        return self.execute_sql(
            """
            SELECT item_code, SUM(quantity) AS inventory_quantity, COUNT(*) AS inventory_rows
            FROM biz_inv
            GROUP BY item_code
            ORDER BY item_code
            """
        )

    def fetch_item_machine_relations(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_item_machine_relation ORDER BY item_code, machine_code")

    def fetch_item_tool_relations(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_item_tool_relation ORDER BY item_code, tool_code")

    def fetch_bom_relations(self) -> list[dict[str, Any]]:
        return self.execute_sql(
            """
            SELECT
              psi.*,
              p.item_code AS output_item_code,
              p.process_code,
              p.id AS process_id_ref
            FROM biz_process_step_input psi
            JOIN biz_process p ON p.id = psi.process_id
            ORDER BY p.item_code, psi.input_item_code
            """
        )

    def fetch_item_substitutions(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_item_substitution ORDER BY item_code, substitution_item_code")

    def fetch_task_substitution_results(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql(
            "SELECT * FROM biz_item_substitution_result WHERE task_id = :task_id ORDER BY item_code, substitute_item_code",
            {"task_id": task_id},
        )

    def fetch_delay_cost_rows(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql(
            """
            SELECT *
            FROM biz_delay_cost
            WHERE remark LIKE :task_marker
            ORDER BY order_code, id
            """,
            {"task_marker": f"%{task_id}%"},
        )

    def fetch_machines(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_machine ORDER BY machine_code")

    def fetch_tools(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_tool ORDER BY tool_code")

    def fetch_task_logs(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql(
            "SELECT * FROM business_log WHERE task_id = :task_id ORDER BY id",
            {"task_id": task_id},
        )
