from __future__ import annotations

import re
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

import pymysql
from pymysql.cursors import DictCursor

from .config import Settings
from .ontology import OntologyRepository


_NAMED_PARAMETER = re.compile(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)")
_SQLITE_EPOCH_DATETIME = re.compile(
    r"datetime\(\s*([^,()]+?)\s*/\s*1000\s*,\s*'unixepoch'\s*\)", re.IGNORECASE
)


class MySQLRepository:
    """Read-only MySQL access used by graph construction and RCA SQL actions."""

    def __init__(self, settings: Settings, ontology: OntologyRepository) -> None:
        self.settings = settings
        self.ontology = ontology

    def _connect(self) -> pymysql.connections.Connection:
        ssl = {"check_hostname": False} if self.settings.mysql_use_ssl else None
        return pymysql.connect(
            host=self.settings.mysql_host,
            port=self.settings.mysql_port,
            user=self.settings.mysql_username,
            password=self.settings.mysql_password,
            database=self.settings.mysql_database,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=True,
            connect_timeout=10,
            read_timeout=30,
            write_timeout=30,
            ssl=ssl,
        )

    @staticmethod
    def _to_mysql_sql(sql: str) -> str:
        # Existing bindings use SQLite named parameters and epoch conversion.
        # MySQL 8 supports the remaining CTE/window-function syntax directly.
        sql = _SQLITE_EPOCH_DATETIME.sub(r"FROM_UNIXTIME(\1 / 1000)", sql)
        return _NAMED_PARAMETER.sub(r"%(\1)s", sql)

    @staticmethod
    def _normalize(value: Any) -> Any:
        if isinstance(value, Decimal):
            return float(value)
        if isinstance(value, (datetime, date, time)):
            return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="replace")
        return value

    def execute_binding(self, binding_name: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return self.execute_sql(self.ontology.binding_sql(binding_name), params)

    def execute_sql(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            with conn.cursor() as cursor:
                # Preserve the SQLite bindings' `||` string concatenation semantics.
                cursor.execute("SET SESSION sql_mode = CONCAT(@@SESSION.sql_mode, ',PIPES_AS_CONCAT')")
                cursor.execute(self._to_mysql_sql(sql), params or {})
                rows = cursor.fetchall()
        return [{key: self._normalize(value) for key, value in row.items()} for row in rows]

    def fetch_task_cost(self, task_id: int) -> dict[str, Any] | None:
        rows = self.execute_binding("profile_task_costs")
        return next((row for row in rows if int(row["task_id"]) == int(task_id)), None)

    def fetch_cost_results(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_cost_result ORDER BY task_id, id")

    def fetch_order_lines(self, task_id: int, order_code: str) -> list[dict[str, Any]]:
        return self.execute_binding("rank_shortage_items", {"task_id": task_id, "order_code": order_code})

    def fetch_item_supply(self, task_id: int, item_code: str, baseline_task_id: int | None = None) -> dict[str, Any]:
        rows = self.execute_binding("inspect_item_supply", {"task_id": task_id, "baseline_task_id": baseline_task_id, "item_code": item_code})
        return rows[0] if rows else {}

    def fetch_item_resources(self, item_code: str) -> dict[str, Any]:
        rows = self.execute_binding("inspect_item_resources", {"item_code": item_code})
        return rows[0] if rows else {}

    def fetch_item_logs(self, task_id: int, item_code: str | None) -> list[dict[str, Any]]:
        return self.execute_binding("inspect_business_log", {"task_id": task_id, "item_code": item_code})

    def fetch_item_production_by_resource(self, task_id: int, item_code: str) -> list[dict[str, Any]]:
        return self.execute_binding("inspect_production_by_resource", {"task_id": task_id, "item_code": item_code})

    def fetch_shortages(self, task_id: int, order_code: str | None = None) -> list[dict[str, Any]]:
        return self.execute_binding("detect_order_shortage", {"task_id": task_id, "order_code": order_code})

    def fetch_late_deliveries(self, task_id: int, order_code: str | None = None) -> list[dict[str, Any]]:
        return self.execute_binding("detect_late_delivery", {"task_id": task_id, "order_code": order_code})

    def fetch_task(self, task_id: int) -> dict[str, Any] | None:
        rows = self.execute_sql("SELECT * FROM algorithm_task WHERE task_id = :task_id", {"task_id": task_id})
        return rows[0] if rows else None

    def fetch_order_headers(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT order_code, lot, MAX(last_due_date) AS last_due_date, MAX(priority) AS priority, MAX(allow_backlog) AS allow_backlog, SUM(quantity) AS order_quantity, COUNT(*) AS line_count FROM biz_order GROUP BY order_code, lot ORDER BY order_code")

    def fetch_order_rows(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_order ORDER BY order_code, item_code")

    def fetch_task_delivery_rows(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_order_delivery_result WHERE task_id = :task_id ORDER BY order_code, item_code, id", {"task_id": task_id})

    def fetch_task_production_rows(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_machine_production_result WHERE task_id = :task_id ORDER BY item_code, machine_code, id", {"task_id": task_id})

    def fetch_task_production_aggregate(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT task_id, item_code, machine_code, tool_code, SUM(amount) AS produced_quantity, COUNT(*) AS production_rows, MIN(day) AS first_day_raw, MAX(day) AS last_day_raw, MIN(FROM_UNIXTIME(day / 1000)) AS first_day_utc, MAX(FROM_UNIXTIME(day / 1000)) AS last_day_utc FROM biz_machine_production_result WHERE task_id = :task_id GROUP BY task_id, item_code, machine_code, tool_code ORDER BY item_code, machine_code, tool_code", {"task_id": task_id})

    def fetch_items(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_item ORDER BY item_code")

    def fetch_inventory_aggregate(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT item_code, SUM(quantity) AS inventory_quantity, COUNT(*) AS inventory_rows FROM biz_inv GROUP BY item_code ORDER BY item_code")

    def fetch_item_machine_relations(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_item_machine_relation ORDER BY item_code, machine_code")

    def fetch_item_tool_relations(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_item_tool_relation ORDER BY item_code, tool_code")

    def fetch_bom_relations(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT psi.*, p.item_code AS output_item_code, p.process_code, p.id AS process_id_ref FROM biz_process_step_input psi JOIN biz_process p ON p.id = psi.process_id ORDER BY p.item_code, psi.input_item_code")

    def fetch_item_substitutions(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_item_substitution ORDER BY item_code, substitution_item_code")

    def fetch_task_substitution_results(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_item_substitution_result WHERE task_id = :task_id ORDER BY item_code, substitute_item_code", {"task_id": task_id})

    def fetch_delay_cost_rows(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_delay_cost WHERE remark LIKE :task_marker ORDER BY order_code, id", {"task_marker": f"%{task_id}%"})

    def fetch_machines(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_machine ORDER BY machine_code")

    def fetch_tools(self) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM biz_tool ORDER BY tool_code")

    def fetch_task_logs(self, task_id: int) -> list[dict[str, Any]]:
        return self.execute_sql("SELECT * FROM business_log WHERE task_id = :task_id ORDER BY id", {"task_id": task_id})
