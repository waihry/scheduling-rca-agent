# -*- coding: utf-8 -*-
"""Seed a third RCA demo sample: delivery posting / mapping anomaly.

This sample is intentionally different from:
- material or substitution shortage cases
- machine / tool capacity or sequencing cases

It keeps master data clean by selecting an existing item, machine and tool
relationship from the database, then adds only task-scoped result rows.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


TASK_ID = 2066794497420955650
ORDER_CODE = "O_1780628143001"
GRAPH_HINT = "sample_delivery_posting_anomaly_v1"

DUE_DAY = "2026-06-20 00:00:00"
PRODUCTION_DAY = "2026-06-19 00:00:00"
LATE_DELIVERY_DAY = "2026-06-22 00:00:00"

ORDER_QTY = 180
LATE_QTY = 64
ON_TIME_QTY = ORDER_QTY - LATE_QTY
BACKLOG_COST = 50
DELAY_DAYS = 2
DELAY_COST = LATE_QTY * DELAY_DAYS * BACKLOG_COST


def epoch_ms(value: str) -> int:
    return int(datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def next_id(conn: sqlite3.Connection, table: str) -> int:
    row = conn.execute(f"SELECT COALESCE(MAX(CAST(id AS INTEGER)), 0) + 1 FROM {table}").fetchone()
    return int(row[0])


def add_next_id(conn: sqlite3.Connection, table: str, values: dict[str, Any]) -> dict[str, Any]:
    if "id" in columns(conn, table):
        values["id"] = next_id(conn, table)
    return values


def insert_row(conn: sqlite3.Connection, table: str, values: dict[str, Any]) -> None:
    cols = [col for col in values if col in columns(conn, table)]
    placeholders = ", ".join("?" for _ in cols)
    sql = f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders})"
    conn.execute(sql, [values[col] for col in cols])


def clone_row(conn: sqlite3.Connection, table: str) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    order_col = "id" if "id" in columns(conn, table) else "rowid"
    row = conn.execute(f"SELECT * FROM {table} ORDER BY {order_col} DESC LIMIT 1").fetchone()
    return dict(row) if row else {}


def choose_existing_resource(conn: sqlite3.Connection) -> tuple[str, str, str]:
    preferred_sql = """
        SELECT im.item_code, MIN(im.machine_code) AS machine_code, MIN(it.tool_code) AS tool_code
        FROM biz_item_machine_relation im
        JOIN biz_item_tool_relation it ON it.item_code = im.item_code
        WHERE im.item_code NOT IN ('item_0', 'item_113', 'item_337', 'item_412')
          AND CAST(SUBSTR(im.item_code, 6) AS INTEGER) >= 100
        GROUP BY im.item_code
        ORDER BY CAST(SUBSTR(im.item_code, 6) AS INTEGER)
        LIMIT 1
        """
    fallback_sql = """
        SELECT im.item_code, MIN(im.machine_code) AS machine_code, MIN(it.tool_code) AS tool_code
        FROM biz_item_machine_relation im
        JOIN biz_item_tool_relation it ON it.item_code = im.item_code
        WHERE im.item_code NOT IN ('item_0', 'item_113', 'item_337', 'item_412')
        GROUP BY im.item_code
        ORDER BY CAST(SUBSTR(im.item_code, 6) AS INTEGER) DESC
        LIMIT 1
        """
    row = conn.execute(preferred_sql).fetchone() or conn.execute(fallback_sql).fetchone()
    if not row:
        raise RuntimeError("No existing item/machine/tool relationship found.")
    return str(row["item_code"]), str(row["machine_code"]), str(row["tool_code"])


def delete_existing_sample(conn: sqlite3.Connection) -> None:
    for table in (
        "biz_order_delivery_result",
        "biz_machine_production_result",
        "biz_item_substitution_result",
        "biz_item_substitution_log",
        "business_log",
        "biz_cost_result",
        "algorithm_task",
    ):
        if "task_id" in columns(conn, table):
            conn.execute(f"DELETE FROM {table} WHERE task_id = ?", (TASK_ID,))
    conn.execute("DELETE FROM biz_delay_cost WHERE order_code = ?", (ORDER_CODE,))
    conn.execute("DELETE FROM biz_order WHERE order_code = ?", (ORDER_CODE,))


def main() -> None:
    db_path = repo_root() / "data" / "demo.db"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        item_code, machine_code, tool_code = choose_existing_resource(conn)
        delete_existing_sample(conn)

        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        task = clone_row(conn, "algorithm_task")
        task.update(add_next_id(conn, "algorithm_task",
            {
                "task_id": TASK_ID,
                "status": task.get("status") or "SUCCESS",
                "type": task.get("type") or "SCHEDULING",
                "remark": f"{GRAPH_HINT}: delivery posting anomaly demo",
                "create_time": now,
                "update_time": now,
            }
        ))
        insert_row(conn, "algorithm_task", task)

        cost = clone_row(conn, "biz_cost_result")
        cost.update(
            {
                "id": next_id(conn, "biz_cost_result"),
                "task_id": TASK_ID,
                "production_cost": 0,
                "setup_cost": 0,
                "delay_cost": DELAY_COST,
                "expiry_cost": 0,
                "holding_cost": 0,
                "safe_holding_cost": 0,
                "substitution_cost": 0,
                "total_cost": DELAY_COST,
                "remark": f"{GRAPH_HINT}: {LATE_QTY} late x {DELAY_DAYS} days x {BACKLOG_COST}",
                "create_time": now,
                "update_time": now,
            }
        )
        insert_row(conn, "biz_cost_result", cost)

        order = clone_row(conn, "biz_order")
        order.update(
            {
                "id": next_id(conn, "biz_order"),
                "order_code": ORDER_CODE,
                "lot": order.get("lot") or ORDER_CODE,
                "last_due_date": DUE_DAY,
                "item_code": item_code,
                "quantity": ORDER_QTY,
                "priority": 9,
                "allow_backlog": 1,
                "remark": f"{GRAPH_HINT}: production finished before due date; delivery posting is late",
                "create_time": now,
                "update_time": now,
            }
        )
        insert_row(conn, "biz_order", order)

        delay = clone_row(conn, "biz_delay_cost")
        delay.update(
            {
                "id": next_id(conn, "biz_delay_cost"),
                "order_code": ORDER_CODE,
                "backlog_cost": BACKLOG_COST,
                "time_variant": delay.get("time_variant") or "day",
                "time": DELAY_DAYS,
                "value": DELAY_COST,
                "remark": f"{GRAPH_HINT}: task_id={TASK_ID}; cost generated by late delivery posting",
                "create_time": now,
                "update_time": now,
            }
        )
        insert_row(conn, "biz_delay_cost", delay)

        delivery_template = clone_row(conn, "biz_order_delivery_result")
        for qty, delivery_day, batch_suffix in (
            (ON_TIME_QTY, DUE_DAY, "ONTIME"),
            (LATE_QTY, LATE_DELIVERY_DAY, "POSTED_LATE"),
        ):
            row = dict(delivery_template)
            row.update(
                {
                    "id": next_id(conn, "biz_order_delivery_result"),
                    "task_id": TASK_ID,
                    "order_code": ORDER_CODE,
                    "quantity": qty,
                    "item_code": item_code,
                    "batch_id": f"{ORDER_CODE}_{batch_suffix}",
                    "delivery_day": epoch_ms(delivery_day),
                    "production_start_day": epoch_ms(PRODUCTION_DAY),
                    "production_end_day": epoch_ms(PRODUCTION_DAY),
                    "remark": f"{GRAPH_HINT}: production_end={PRODUCTION_DAY}, delivery_day={delivery_day}",
                    "create_time": now,
                    "update_time": now,
                }
            )
            insert_row(conn, "biz_order_delivery_result", row)

        production_template = clone_row(conn, "biz_machine_production_result")
        row = dict(production_template)
        row.update(
            {
                "id": next_id(conn, "biz_machine_production_result"),
                "task_id": TASK_ID,
                "item_code": item_code,
                "machine_code": machine_code,
                "tool_code": tool_code,
                "amount": ORDER_QTY,
                "day": epoch_ms(PRODUCTION_DAY),
                "position": 1,
                "remark": f"{GRAPH_HINT}: all {item_code} output completed before due date",
                "create_time": now,
                "update_time": now,
            }
        )
        insert_row(conn, "biz_machine_production_result", row)

        log_template = clone_row(conn, "business_log")
        logs = [
            (
                "delivery_posting",
                f"任务 {TASK_ID} 订单 {ORDER_CODE} 需求 {ORDER_QTY}，物料 {item_code} 已在 {PRODUCTION_DAY} 由 {machine_code} 使用 {tool_code} 完成全部生产，早于订单到期日 {DUE_DAY}。",
            ),
            (
                "delivery_posting",
                f"订单 {ORDER_CODE} 其中 {LATE_QTY} 件的 production_end_day 早于到期日，但 delivery_day 被登记为 {LATE_DELIVERY_DAY}，形成 {LATE_QTY} × {DELAY_DAYS} × {BACKLOG_COST} = {DELAY_COST} 的延期成本。",
            ),
            (
                "delivery_posting",
                f"该样例根因设计为交付登记/订单交付口径异常，不是 BOM 原料不足、替代料不足、设备负载或工装容量限制。",
            ),
        ]
        for log_type, text in logs:
            row = dict(log_template)
            row.update(
                {
                    "id": next_id(conn, "business_log"),
                    "task_id": TASK_ID,
                    "type": log_type,
                    "log": text,
                    "remark": GRAPH_HINT,
                    "create_time": now,
                    "update_time": now,
                }
            )
            insert_row(conn, "business_log", row)

        conn.commit()
        print(f"Seeded delivery posting anomaly sample in {db_path}")
        print(f"task_id={TASK_ID}")
        print(f"order_code={ORDER_CODE}")
        print(f"item_code={item_code}, machine_code={machine_code}, tool_code={tool_code}")
        print(f"delay_cost={DELAY_COST}, late_quantity={LATE_QTY}, delay_days={DELAY_DAYS}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
