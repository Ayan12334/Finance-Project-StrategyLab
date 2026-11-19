from __future__ import annotations

import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA_VERSION = 1
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def connect_database(database_path: str | Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(database_path), detect_types=sqlite3.PARSE_DECLTYPES)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_database(database_path: str | Path) -> None:
    path = Path(database_path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    existed_before = path.exists()
    connection = connect_database(path)
    try:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        has_user_tables = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' LIMIT 1"
        ).fetchone() is not None

        if version not in (0, SCHEMA_VERSION):
            raise RuntimeError(
                f"Database schema version {version} is unsupported; expected {SCHEMA_VERSION}. "
                "The database was left unchanged."
            )
        if version == 0 and has_user_tables:
            raise RuntimeError(
                "The database contains tables but no recognised schema version. "
                "It was left unchanged."
            )
        if version == SCHEMA_VERSION:
            return

        schema = SCHEMA_PATH.read_text(encoding="utf-8")
        connection.executescript("BEGIN IMMEDIATE;\n" + schema + f"\nPRAGMA user_version = {SCHEMA_VERSION};\nCOMMIT;")
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        if not existed_before and path.exists():
            connection.close()
            path.unlink(missing_ok=True)
            raise
        raise
    finally:
        if connection:
            connection.close()


def get_db() -> sqlite3.Connection:
    if "database" not in g:
        g.database = connect_database(current_app.config["DATABASE_PATH"])
    return g.database


def close_db(_error: BaseException | None = None) -> None:
    database = g.pop("database", None)
    if database is not None:
        database.close()


def register_db_hooks(app) -> None:
    app.teardown_appcontext(close_db)
