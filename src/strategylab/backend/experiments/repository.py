from __future__ import annotations

import sqlite3
import json
from typing import Any

from flask import current_app

from strategylab.backend.db import connect_database


class NameConflictError(ValueError):
    pass


class RequestConflictError(ValueError):
    pass


def _connect() -> sqlite3.Connection:
    return connect_database(current_app.config["DATABASE_PATH"])


def begin_request(user_id: int, request_id: str, request_hash: str, calculation_hash: str, now: float) -> dict[str, Any]:
    connection = _connect()
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT request_hash, calculation_hash, status, experiment_id FROM run_requests WHERE user_id = ? AND request_id = ?",
            (user_id, request_id),
        ).fetchone()
        if row:
            if row["request_hash"] != request_hash:
                raise RequestConflictError("This request ID was already used with a different payload.")
            connection.commit()
            return {**dict(row), "created": False}
        connection.execute(
            "INSERT INTO run_requests (user_id, request_id, request_hash, calculation_hash, status, created_at, updated_at) VALUES (?, ?, ?, ?, 'running', ?, ?)",
            (user_id, request_id, request_hash, calculation_hash, now, now),
        )
        connection.commit()
        return {"request_hash": request_hash, "calculation_hash": calculation_hash, "status": "running", "experiment_id": None, "created": True}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def get_request(user_id: int, request_id: str) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute(
            "SELECT request_hash, calculation_hash, status, experiment_id FROM run_requests WHERE user_id = ? AND request_id = ?",
            (user_id, request_id),
        ).fetchone()
        return dict(row) if row else None


def set_request_status(user_id: int, request_id: str, status: str, now: float) -> None:
    with _connect() as connection:
        connection.execute(
            "UPDATE run_requests SET status = ?, updated_at = ? WHERE user_id = ? AND request_id = ? AND status != 'completed'",
            (status, now, user_id, request_id),
        )


def mark_cached_output_save_failed(
    user_id: int, request_id: str, request_hash: str, calculation_hash: str, now: float,
) -> bool:
    """Recover a completed in-memory calculation whose failure status could not be recorded."""
    with _connect() as connection:
        cursor = connection.execute(
            "UPDATE run_requests SET status = 'save_failed', updated_at = ? "
            "WHERE user_id = ? AND request_id = ? AND request_hash = ? "
            "AND calculation_hash = ? AND status = 'running'",
            (now, user_id, request_id, request_hash, calculation_hash),
        )
        return cursor.rowcount == 1


def save_result(
    user_id: int,
    request_id: str,
    name: str,
    name_key: str,
    settings: dict[str, Any],
    result: dict[str, Any],
    snapshot_id: str,
    completed_at: float,
) -> int:
    connection = _connect()
    try:
        connection.execute("BEGIN IMMEDIATE")
        request = connection.execute(
            "SELECT status, calculation_hash FROM run_requests WHERE user_id = ? AND request_id = ?",
            (user_id, request_id),
        ).fetchone()
        if request is None:
            raise RequestConflictError("The experiment request is no longer available.")
        if request["status"] == "completed":
            row = connection.execute(
                "SELECT id FROM experiments WHERE user_id = ? AND request_id = ?", (user_id, request_id)
            ).fetchone()
            if row is None:
                raise RequestConflictError("The completed experiment could not be found.")
            connection.commit()
            return int(row["id"])
        if request["calculation_hash"] != settings["calculation_hash"]:
            raise RequestConflictError("The request settings do not match the computed output.")

        run_settings = settings["runs"]
        run_results = result["runs"]
        strategy_label = run_settings[0]["strategy"] if settings["experiment_type"] == "single" else "comparison"
        cursor = connection.execute(
            """INSERT INTO experiments (
                user_id, request_id, name, name_key, experiment_type, strategy, dataset_id, dataset_version, snapshot_id,
                start_date, end_date, starting_balance, buy_percentage, fee_percentage,
                calculation_version, engine_version, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, request_id, name, name_key, settings["experiment_type"], strategy_label,
             settings["dataset_id"], settings["dataset_version"], snapshot_id, settings["start_date"],
             settings["end_date"], settings["starting_balance"], settings["buy_percentage"], 0.0,
             run_settings[0]["calculation_version"], run_settings[0]["engine_version"], completed_at),
        )
        experiment_id = int(cursor.lastrowid)
        for role, (run_setting, run_result) in enumerate(zip(run_settings, run_results), start=0):
            strategy_role = "A" if role == 0 else "B"
            connection.execute(
                "INSERT INTO experiment_runs (experiment_id, role, strategy, starting_balance, buy_percentage, sell_percentage, short_window, long_window, fee_percentage, calculation_version, engine_version, remaining_cash, quantity, warnings_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (experiment_id, strategy_role, run_setting["strategy"], run_setting["starting_balance"],
                 run_setting["buy_percentage"], run_setting.get("sell_percentage"), run_setting.get("short_window"),
                 run_setting.get("long_window"), 0.0, run_setting["calculation_version"], run_setting["engine_version"],
                 run_result["remaining_cash"], run_result["quantity"], json.dumps(run_result.get("warnings", []))),
            )
            connection.executemany(
                "INSERT INTO experiment_transactions (experiment_id, strategy_role, sequence, execution_date, decision_date, action, quantity, execution_price, transaction_value, fee) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(experiment_id, strategy_role, index, item["execution_date"], item.get("decision_date"), item["action"], item["quantity"], item["execution_price"], item["transaction_value"], item["fee"])
                 for index, item in enumerate(run_result["transactions"], start=1)],
            )
            connection.executemany(
                "INSERT INTO experiment_values (experiment_id, strategy_role, trading_date, cash, quantity, holdings_value, investment_value) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(experiment_id, strategy_role, item["trading_date"], item["cash"], item["quantity"], item["holdings_value"], item["investment_value"])
                 for item in run_result["daily_values"]],
            )
            connection.executemany(
                "INSERT INTO experiment_metrics (experiment_id, strategy_role, metric_key, metric_value, undefined_reason) VALUES (?, ?, ?, ?, NULL)",
                [(experiment_id, strategy_role, key, value) for key, value in run_result["metrics"].items()],
            )
        connection.execute(
            "UPDATE run_requests SET status = 'completed', experiment_id = ?, updated_at = ? WHERE user_id = ? AND request_id = ?",
            (experiment_id, completed_at, user_id, request_id),
        )
        connection.commit()
        return experiment_id
    except sqlite3.IntegrityError as error:
        connection.rollback()
        if "experiments.user_id, experiments.name_key" in str(error):
            raise NameConflictError("An experiment with this name already exists in your account.") from error
        raise
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def list_experiments(user_id: int, search: str, category: str, sort: str) -> list[dict[str, Any]]:
    sort_columns = {
        "newest": "completed_at DESC, id DESC",
        "oldest": "completed_at ASC, id ASC",
        "name-asc": "name_key ASC, id ASC",
        "name-desc": "name_key DESC, id DESC",
    }
    if sort not in sort_columns:
        raise ValueError("Choose a supported history sort order.")
    conditions = ["user_id = ?"]
    parameters: list[Any] = [user_id]
    if search:
        conditions.append("instr(name_key, ?) > 0")
        parameters.append(search.strip().casefold())
    if category == "single":
        conditions.append("experiment_type = 'single'")
    elif category == "comparison":
        conditions.append("experiment_type = 'comparison'")
    elif category not in ("all", "etf"):
        raise ValueError("Choose a supported history filter.")
    query = f"SELECT id, name, experiment_type, strategy, dataset_id, dataset_version, start_date, end_date, starting_balance, buy_percentage, fee_percentage, completed_at FROM experiments WHERE {' AND '.join(conditions)} ORDER BY {sort_columns[sort]}"
    with _connect() as connection:
        return [dict(row) for row in connection.execute(query, parameters).fetchall()]


def count_experiments(user_id: int) -> int:
    with _connect() as connection:
        return int(connection.execute("SELECT count(*) FROM experiments WHERE user_id = ?", (user_id,)).fetchone()[0])


def get_experiment(user_id: int, experiment_id: int) -> dict[str, Any] | None:
    with _connect() as connection:
        experiment = connection.execute("SELECT * FROM experiments WHERE id = ? AND user_id = ?", (experiment_id, user_id)).fetchone()
        if experiment is None:
            return None
        experiment = dict(experiment)
        experiment["runs"] = []
        run_rows = connection.execute("SELECT * FROM experiment_runs WHERE experiment_id = ? ORDER BY role", (experiment_id,)).fetchall()
        for run_row in run_rows:
            run = dict(run_row)
            run["warnings"] = json.loads(run.pop("warnings_json"))
            run["transactions"] = [dict(row) for row in connection.execute(
                "SELECT execution_date, decision_date, action, quantity, execution_price, transaction_value, fee FROM experiment_transactions WHERE experiment_id = ? AND strategy_role = ? ORDER BY sequence",
                (experiment_id, run["role"]),
            )]
            for transaction in run["transactions"]:
                if transaction["decision_date"] is None:
                    transaction.pop("decision_date")
            run["daily_values"] = [dict(row) for row in connection.execute(
                "SELECT trading_date, cash, quantity, holdings_value, investment_value FROM experiment_values WHERE experiment_id = ? AND strategy_role = ? ORDER BY trading_date",
                (experiment_id, run["role"]),
            )]
            run["metrics"] = {row["metric_key"]: row["metric_value"] for row in connection.execute(
                "SELECT metric_key, metric_value FROM experiment_metrics WHERE experiment_id = ? AND strategy_role = ?", (experiment_id, run["role"])
            )}
            experiment["runs"].append(run)
        if experiment["runs"]:
            primary = experiment["runs"][0]
            experiment.update({key: primary[key] for key in ("strategy", "transactions", "daily_values", "metrics")})
            experiment["strategy_settings"] = {key: primary.get(key) for key in ("sell_percentage", "short_window", "long_window", "calculation_version", "engine_version")}
        return experiment


def rename_experiment(user_id: int, experiment_id: int, name: str, name_key: str) -> bool:
    try:
        with _connect() as connection:
            cursor = connection.execute("UPDATE experiments SET name = ?, name_key = ? WHERE id = ? AND user_id = ?", (name, name_key, experiment_id, user_id))
            return cursor.rowcount == 1
    except sqlite3.IntegrityError as error:
        if "experiments.user_id, experiments.name_key" in str(error):
            raise NameConflictError("An experiment with this name already exists in your account.") from error
        raise


def delete_experiment(user_id: int, experiment_id: int) -> bool:
    with _connect() as connection:
        cursor = connection.execute("DELETE FROM experiments WHERE id = ? AND user_id = ?", (experiment_id, user_id))
        return cursor.rowcount == 1
