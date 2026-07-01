from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    sqlite_db_path: Path
    ontology_resources_path: Path
    ontology_sql_path: Path
    neo4j_uri: str
    neo4j_user: str
    neo4j_password: str
    max_orders: int = 3
    max_items_per_order: int = 5
    max_logs_per_item: int = 3
    max_production_rows_per_item: int = 5


def _path_env(name: str, default: str) -> Path:
    return Path(os.environ.get(name, default)).resolve()


def load_settings() -> Settings:
    return Settings(
        sqlite_db_path=_path_env("SQLITE_DB_PATH", "/app/data/demo.db"),
        ontology_resources_path=_path_env(
            "ONTOLOGY_RESOURCES_PATH",
            "/app/case/order_delay_rca/ontology/order-delay-resources.json",
        ),
        ontology_sql_path=_path_env(
            "ONTOLOGY_SQL_PATH",
            "/app/case/order_delay_rca/ontology/order-delay-sql.json",
        ),
        neo4j_uri=os.environ.get("NEO4J_URI", "bolt://neo4j:7687"),
        neo4j_user=os.environ.get("NEO4J_USER", "neo4j"),
        neo4j_password=os.environ.get("NEO4J_PASSWORD", "password"),
        max_orders=int(os.environ.get("RCA_MAX_ORDERS", "3")),
        max_items_per_order=int(os.environ.get("RCA_MAX_ITEMS_PER_ORDER", "5")),
        max_logs_per_item=int(os.environ.get("RCA_MAX_LOGS_PER_ITEM", "3")),
        max_production_rows_per_item=int(os.environ.get("RCA_MAX_PRODUCTION_ROWS_PER_ITEM", "5")),
    )
