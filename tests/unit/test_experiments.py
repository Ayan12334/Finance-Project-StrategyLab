from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from pathlib import Path
import pytest

from strategylab.backend.db import init_database
from strategylab.backend.experiments import repository, services
from strategylab import create_app
from tests.helpers import login_account, register_account


def write_experiment_dataset(directory: Path, include_2019_context: bool = False) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    raw = b'{"test_fixture":"synthetic only"}\n'
    records = []
    fixture_rows = [
        ("2020-01-02", 10.0, 12.0),
        ("2020-01-03", 11.0, 8.0),
        ("2020-01-06", 9.0, 15.0),
        ("2020-01-07", 20.0, 22.0),
    ]
    context_rows = [("2019-12-31", 100.0, 100.0)] if include_2019_context else []
    for day, opening, closing in context_rows + fixture_rows:
        records.append({
            "date": day, "open": opening, "high": max(opening, closing) + 1,
            "low": min(opening, closing) - 1, "close": closing, "adjclose": closing,
            "volume": 10, "selectable": day >= "2020-01-01",
        })
    prepared = {
        "dataset_id": "iitu-lse", "version": "2020-2024-v1", "schema_version": 1,
        "symbol": "IITU.L", "quote_currency": "GBp", "price_currency": "GBP",
        "timezone": "Europe/London", "records": records,
    }
    raw_path = directory / "iitu_source_snapshot.private.json"
    prepared_path = directory / "iitu-2020-2024.v1.json"
    raw_path.write_bytes(raw)
    prepared_bytes = (json.dumps(prepared, separators=(",", ":")) + "\n").encode()
    prepared_path.write_bytes(prepared_bytes)
    manifest = {
        "dataset_id": "iitu-lse", "version": "2020-2024-v1", "display_currency": "GBP",
        "quote_currency": "GBp",
        "price_transformation": "All source price fields are multiplied by 0.01 exactly once; volume is unchanged.",
        "selectable_period": {"start": "2020-01-01", "end": "2024-12-31"},
        "selectable_first_record": fixture_rows[0][0], "selectable_last_record": fixture_rows[-1][0],
        "record_counts": {"source_total": len(records), "selectable": len(fixture_rows), "context": len(context_rows)},
        "validation": {"high_low_bound_warning_count": 0, "high_low_bound_warning_dates": []},
        "checksums": {"raw_sha256": hashlib.sha256(raw).hexdigest(), "prepared_sha256": hashlib.sha256(prepared_bytes).hexdigest()},
    }
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def authenticated(client, email="alpha@example.com"):
    register_account(client, email)
    response, token = login_account(client, email)
    assert response.status_code == 200
    return {"Authorization": f"Bearer {token}"}


def payload(request_id="44e9b774-a6d4-4cb1-8987-d47c16a81d73", **changes):
    values = {
        "request_id": request_id,
        "experiment_name": "IITU partial allocation",
        "strategy": "buy_and_hold",
        "dataset_id": "iitu-lse",
        "dataset_version": "2020-2024-v1",
        "start_date": "2020-01-02",
        "end_date": "2020-01-06",
        "starting_balance": 1000,
        "buy_percentage": 50,
    }
    values.update(changes)
    return values


def comparison_payload(request_id="e8d39b3c-4b25-4b6d-9849-a4d897a8c775", **changes):
    values = {
        "request_id": request_id,
        "experiment_name": "Independent A B comparison",
        "experiment_type": "comparison",
        "dataset_id": "iitu-lse",
        "dataset_version": "2020-2024-v1",
        "start_date": "2020-01-02",
        "end_date": "2020-01-07",
        "starting_balance": 1000,
        "buy_percentage": 50,
        "strategy_a": "buy_and_hold",
        "strategy_b": "moving_average_crossover",
        "sell_percentage": 40,
        "short_window_b": 1,
        "long_window_b": 2,
    }
    values.update(changes)
    return values


def setup_dataset(app, tmp_path):
    directory = tmp_path / "experiment-data"
    write_experiment_dataset(directory)
    app.config["DATASET_DATA_DIR"] = str(directory)
    return directory


def test_run_saves_hand_calculated_values_once_and_reads_without_market_files(app, client, tmp_path):
    data_dir = setup_dataset(app, tmp_path)
    headers = authenticated(client)
    response = client.post("/api/experiments/run", headers=headers, json=payload())
    assert response.status_code == 201
    experiment = response.json["experiment"]
    assert experiment["name"] == "IITU partial allocation"
    assert experiment["snapshot_id"]
    assert [row["investment_value"] for row in experiment["daily_values"]] == [1100, 900, 1250]
    assert experiment["transactions"] == [{
        "execution_date": "2020-01-02", "action": "buy", "quantity": 50,
        "execution_price": 10, "transaction_value": 500, "fee": 0,
    }]
    assert experiment["metrics"]["profit_loss"] == 250
    assert experiment["metrics"]["maximum_drawdown"] == 100 * (1 - 900 / 1100)
    assert experiment["metrics"]["total_fees"] == 0
    assert experiment["metrics"]["number_of_transactions"] == 1

    app.config["DATASET_DATA_DIR"] = str(tmp_path / "removed-market-files")
    stored = client.get(f"/api/experiments/{experiment['id']}", headers=headers)
    assert stored.status_code == 200
    assert stored.json["experiment"]["daily_values"] == experiment["daily_values"]
    assert data_dir.exists()


def test_calendar_regression_2_to_6_january_selects_three_records_and_executes_same_period(app, client, tmp_path):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    period_response = client.post(
        "/api/datasets/iitu-lse/2020-2024-v1/period",
        headers=headers,
        json={"start_date": "2020-01-02", "end_date": "2020-01-06"},
    )
    assert period_response.status_code == 200
    assert period_response.json["start_date"] == "2020-01-02"
    assert period_response.json["end_date"] == "2020-01-06"
    assert period_response.json["trading_record_count"] == 3

    run_response = client.post(
        "/api/experiments/run",
        headers=headers,
        json=payload(start_date=period_response.json["start_date"], end_date=period_response.json["end_date"]),
    )
    assert run_response.status_code == 201, run_response.json
    experiment = run_response.json["experiment"]
    assert (experiment["start_date"], experiment["end_date"]) == ("2020-01-02", "2020-01-06")
    assert [row["trading_date"] for row in experiment["daily_values"]] == ["2020-01-02", "2020-01-03", "2020-01-06"]
    assert experiment["transactions"][0]["execution_date"] == "2020-01-02"


def test_comparison_saves_two_independent_runs_atomically_and_filters_history(app, client, tmp_path):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    response = client.post("/api/experiments/run", headers=headers, json=comparison_payload())
    assert response.status_code == 201
    experiment = response.json["experiment"]
    assert experiment["experiment_type"] == "comparison"
    assert [run["role"] for run in experiment["runs"]] == ["A", "B"]
    assert [run["strategy"] for run in experiment["runs"]] == ["buy_and_hold", "moving_average_crossover"]
    assert experiment["runs"][0]["starting_balance"] == experiment["runs"][1]["starting_balance"] == 1000
    assert experiment["runs"][0]["transactions"][0]["execution_date"] == "2020-01-02"
    assert experiment["runs"][1]["transactions"][0]["execution_date"] == "2020-01-07"
    assert experiment["runs"][0]["transactions"] != experiment["runs"][1]["transactions"]
    assert len(experiment["runs"][0]["daily_values"]) == len(experiment["runs"][1]["daily_values"]) == 4
    assert client.get("/api/experiments?filter=single", headers=headers).json["experiments"] == []
    assert client.get("/api/experiments?filter=comparison", headers=headers).json["experiments"][0]["experiment_type"] == "comparison"
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 1
        assert connection.execute("SELECT count(*) FROM experiment_runs").fetchone()[0] == 2
        assert connection.execute("SELECT count(*) FROM experiment_metrics").fetchone()[0] == 14


def test_crossover_service_uses_selectable_records_before_start_and_excludes_2019_rows_from_results(app, client, tmp_path):
    directory = tmp_path / "experiment-data"
    write_experiment_dataset(directory, include_2019_context=True)
    app.config["DATASET_DATA_DIR"] = str(directory)
    headers = authenticated(client)
    request = payload(
        experiment_type="single", strategy="moving_average_crossover", sell_percentage=50,
        short_window=1, long_window=2, start_date="2020-01-06", end_date="2020-01-07",
    )
    result = client.post("/api/experiments/run", headers=headers, json=request)
    assert result.status_code == 201, result.json
    experiment = result.json["experiment"]
    assert [row["trading_date"] for row in experiment["daily_values"]] == ["2020-01-06", "2020-01-07"]
    assert experiment["transactions"][0]["decision_date"] == "2020-01-06"
    assert experiment["transactions"][0]["execution_date"] == "2020-01-07"


def test_comparison_rejects_identical_effective_pairs_and_hidden_settings(app, client, tmp_path):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    same_buy_hold = comparison_payload(strategy_a="buy_and_hold", strategy_b="buy_and_hold", sell_percentage=None, short_window_b=None, long_window_b=None)
    assert client.post("/api/experiments/run", headers=headers, json=same_buy_hold).status_code == 400
    same_cross = comparison_payload(strategy_a="moving_average_crossover", strategy_b="moving_average_crossover", short_window_a=1, long_window_a=2)
    same_cross.pop("short_window_a", None)
    same_cross.pop("long_window_a", None)
    same_cross["short_window_a"] = 1
    same_cross["long_window_a"] = 2
    assert client.post("/api/experiments/run", headers=headers, json=same_cross).status_code == 400
    irrelevant_bh = payload(strategy="buy_and_hold", sell_percentage=50)
    assert client.post("/api/experiments/run", headers=headers, json=irrelevant_bh).status_code == 400


def test_comparison_child_failure_saves_neither_run_and_retry_does_not_recalculate(app, client, tmp_path, monkeypatch):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        connection.execute("CREATE TRIGGER fail_strategy_b BEFORE INSERT ON experiment_metrics WHEN NEW.strategy_role = 'B' BEGIN SELECT RAISE(ABORT, 'fixture failure'); END")
    calls = 0
    calculate = services.calculate_run

    def counted(settings):
        nonlocal calls
        calls += 1
        return calculate(settings)

    monkeypatch.setattr(services, "calculate_run", counted)
    first = client.post("/api/experiments/run", headers=headers, json=comparison_payload())
    assert first.status_code == 200
    assert first.json["saved"] is False
    assert len(first.json["result"]["runs"]) == 2
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM experiment_runs").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM experiment_transactions").fetchone()[0] == 0
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        connection.execute("DROP TRIGGER fail_strategy_b")
    retried = client.post(
        f"/api/experiments/run/{comparison_payload()['request_id']}/retry-save",
        headers=headers, json={"experiment_name": "Independent A B comparison"},
    )
    assert retried.status_code == 201
    assert len(retried.json["experiment"]["runs"]) == 2
    assert calls == 1


def test_failure_in_strategy_b_creates_no_partial_or_single_result(app, client, tmp_path):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    request = comparison_payload(long_window_b=999)
    response = client.post("/api/experiments/run", headers=headers, json=request)
    assert response.status_code == 400
    assert "Strategy B" in response.json["error"]
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM experiment_runs").fetchone()[0] == 0


def test_failed_v2_comparison_migration_rolls_back_without_schema_changes(tmp_path, monkeypatch):
    database_path = tmp_path / "rollback-v2.sqlite3"
    backend = Path(__file__).resolve().parents[2] / "src" / "strategylab" / "backend"
    with sqlite3.connect(database_path) as connection:
        connection.executescript((backend / "schema.sql").read_text(encoding="utf-8"))
        connection.executescript((backend / "migrations" / "002_experiments.sql").read_text(encoding="utf-8"))
        connection.execute("INSERT INTO users(email, password_hash, created_at) VALUES ('kept@example.com', 'hash', 1)")
        connection.execute("PRAGMA user_version = 2")
    bad_migration = tmp_path / "bad-v3.sql"
    bad_migration.write_text("BEGIN IMMEDIATE;\nCREATE TABLE partial_v3 (id INTEGER);\nTHIS IS NOT SQL;", encoding="utf-8")
    monkeypatch.setattr("strategylab.backend.db.COMPARISONS_MIGRATION_PATH", bad_migration)
    with pytest.raises(sqlite3.OperationalError):
        init_database(database_path)
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert connection.execute("SELECT email FROM users").fetchone()[0] == "kept@example.com"
        assert connection.execute("SELECT 1 FROM sqlite_master WHERE name='partial_v3'").fetchone() is None
        assert connection.execute("SELECT 1 FROM sqlite_master WHERE name='experiments_v2'").fetchone() is None


def test_migration_v2_preserves_saved_outputs_and_backfills_only_strategy_a(tmp_path):
    database_path = tmp_path / "saved-v2.sqlite3"
    backend = Path(__file__).resolve().parents[2] / "src" / "strategylab" / "backend"
    with sqlite3.connect(database_path) as connection:
        connection.executescript((backend / "schema.sql").read_text(encoding="utf-8"))
        connection.executescript((backend / "migrations" / "002_experiments.sql").read_text(encoding="utf-8"))
        connection.execute("INSERT INTO users(email, password_hash, created_at) VALUES ('kept@example.com', 'hash', 1)")
        connection.execute("INSERT INTO sessions(user_id, token_digest, created_at, last_activity, expires_at) VALUES (1, 'digest', 1, 1, 999999)")
        connection.execute("INSERT INTO run_requests(user_id, request_id, request_hash, calculation_hash, status, created_at, updated_at) VALUES (1, 'request', 'hash', 'calc', 'completed', 2, 3)")
        connection.execute("INSERT INTO experiments(user_id, request_id, name, name_key, strategy, dataset_id, dataset_version, snapshot_id, start_date, end_date, starting_balance, buy_percentage, fee_percentage, calculation_version, engine_version, completed_at) VALUES (1, 'request', 'Legacy', 'legacy', 'buy_and_hold', 'iitu-lse', '2020-2024-v1', 'snapshot', '2020-01-02', '2020-01-03', 1000, 50, 0, 'buy-and-hold-1', 'pure-python-1', 123)")
        connection.execute("INSERT INTO experiment_transactions(experiment_id, sequence, execution_date, action, quantity, execution_price, transaction_value, fee) VALUES (1, 1, '2020-01-02', 'buy', 50, 10, 500, 0)")
        connection.execute("INSERT INTO experiment_values(experiment_id, trading_date, cash, quantity, holdings_value, investment_value) VALUES (1, '2020-01-02', 500, 50, 500, 1000)")
        connection.execute("INSERT INTO experiment_metrics(experiment_id, metric_key, metric_value, undefined_reason) VALUES (1, 'profit_loss', 0, NULL)")
        connection.execute("UPDATE run_requests SET experiment_id = 1 WHERE request_id = 'request'")
        connection.execute("PRAGMA user_version = 2")
    init_database(database_path)
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
        assert connection.execute("SELECT id, name, completed_at FROM experiments").fetchone() == (1, "Legacy", 123)
        assert connection.execute("SELECT role, strategy, calculation_version FROM experiment_runs").fetchone() == ("A", "buy_and_hold", "buy-and-hold-1")
        assert connection.execute("SELECT count(*) FROM experiment_runs WHERE role = 'B'").fetchone()[0] == 0
        assert connection.execute("SELECT transaction_value FROM experiment_transactions WHERE experiment_id = 1 AND strategy_role = 'A'").fetchone()[0] == 500
        assert connection.execute("SELECT investment_value FROM experiment_values WHERE experiment_id = 1 AND strategy_role = 'A'").fetchone()[0] == 1000
        assert connection.execute("SELECT metric_value FROM experiment_metrics WHERE experiment_id = 1 AND strategy_role = 'A'").fetchone()[0] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    assert len(list(tmp_path.glob("saved-v2.sqlite3.pre-v3-*.bak"))) == 1


def test_account_ownership_history_search_sort_rename_and_delete(app, client, tmp_path):
    setup_dataset(app, tmp_path)
    alpha_headers = authenticated(client)
    beta_headers = authenticated(client, "beta@example.com")
    result = client.post("/api/experiments/run", headers=alpha_headers, json=payload()).json["experiment"]

    assert client.get("/api/experiments", headers=beta_headers).json["experiments"] == []
    assert client.get(f"/api/experiments/{result['id']}", headers=beta_headers).status_code == 404
    listing = client.get("/api/experiments?search=PARTIAL&filter=single&sort=name-asc", headers=alpha_headers)
    assert listing.status_code == 200
    assert len(listing.json["experiments"]) == 1
    assert client.get("/api/experiments?filter=comparison", headers=alpha_headers).json["experiments"] == []
    assert client.get("/api/experiments?sort=unknown", headers=alpha_headers).status_code == 400

    renamed = client.patch(f"/api/experiments/{result['id']}/name", headers=alpha_headers, json={"name": "  New Label  "})
    assert renamed.status_code == 200
    assert renamed.json["experiment"]["name"] == "  New Label  "
    assert client.patch(f"/api/experiments/{result['id']}/name", headers=alpha_headers, json={"name": "   "}).status_code == 400
    assert client.delete(f"/api/experiments/{result['id']}", headers=beta_headers).status_code == 404
    assert client.delete(f"/api/experiments/{result['id']}", headers=alpha_headers).status_code == 200
    assert client.get(f"/api/experiments/{result['id']}", headers=alpha_headers).status_code == 404


def test_names_are_unique_after_casefold_and_trim_only_within_each_account(app, client, tmp_path):
    setup_dataset(app, tmp_path)
    alpha_headers = authenticated(client)
    beta_headers = authenticated(client, "beta@example.com")
    first = client.post("/api/experiments/run", headers=alpha_headers, json=payload()).json["experiment"]
    second_payload = payload("dce8a15d-1504-4b68-a5ae-17e82da6b751", experiment_name=" iitu PARTIAL allocation ")
    duplicate_name = client.post("/api/experiments/run", headers=alpha_headers, json=second_payload)
    assert duplicate_name.status_code == 200
    assert duplicate_name.json["saved"] is False
    assert "already exists" in duplicate_name.json["error"]
    other_name = payload("4d16b5bb-9b3f-46c4-b673-e75cdd3a7d62", experiment_name="Second Name")
    assert client.post("/api/experiments/run", headers=alpha_headers, json=other_name).status_code == 201
    assert client.post("/api/experiments/run", headers=beta_headers, json=payload()).status_code == 201
    conflict = client.patch(f"/api/experiments/{first['id']}/name", headers=alpha_headers, json={"name": " second name "})
    assert conflict.status_code == 409


def test_request_id_is_idempotent_and_changed_payload_is_rejected(app, client, tmp_path):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    first = client.post("/api/experiments/run", headers=headers, json=payload())
    second = client.post("/api/experiments/run", headers=headers, json=payload())
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json["experiment"]["id"] == first.json["experiment"]["id"]
    changed = client.post("/api/experiments/run", headers=headers, json=payload(buy_percentage=60))
    assert changed.status_code == 409
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 1


def test_concurrent_duplicate_request_runs_once(app, tmp_path):
    data_dir = setup_dataset(app, tmp_path)
    first_client = app.test_client()
    second_client = app.test_client()
    headers = authenticated(first_client)
    entered = threading.Event()
    release = threading.Event()
    original = services.calculate_run
    call_count = 0

    def paused_calculation(settings):
        nonlocal call_count
        call_count += 1
        entered.set()
        assert release.wait(5)
        return original(settings)

    services.calculate_run = paused_calculation
    result_box = {}
    worker = threading.Thread(target=lambda: result_box.setdefault("first", first_client.post("/api/experiments/run", headers=headers, json=payload())))
    worker.start()
    try:
        assert entered.wait(5)
        second = second_client.post("/api/experiments/run", headers=headers, json=payload())
        assert second.status_code == 202
    finally:
        release.set()
        worker.join(5)
        services.calculate_run = original
    assert not worker.is_alive()
    assert result_box["first"].status_code == 201
    assert call_count == 1


def test_interrupted_request_is_account_scoped_and_never_marked_completed(app, client, tmp_path):
    directory = setup_dataset(app, tmp_path)
    headers = authenticated(client)
    values, name, _name_key, request_id, request_hash = services.validate_request(payload())
    with app.app_context():
        repository.begin_request(1, request_id, request_hash, values["calculation_hash"], app.config["CLOCK"]())
    assert client.get(f"/api/experiments/requests/{request_id}", headers=headers).json["status"] == "running"

    restarted_app = create_app({
        "TESTING": True,
        "DATABASE_PATH": app.config["DATABASE_PATH"],
        "DATASET_DATA_DIR": str(directory),
        "CLOCK": app.config["CLOCK"],
    })
    restarted_client = restarted_app.test_client()
    status = restarted_client.get(f"/api/experiments/requests/{request_id}", headers=headers)
    assert status.status_code == 200
    assert status.json["status"] == "interrupted"
    assert restarted_client.post("/api/experiments/run", headers=headers, json=payload()).status_code == 409
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 0


def test_save_failure_retry_uses_retained_output_without_recalculation(app, client, tmp_path, monkeypatch):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    original_save = services.repository.save_result
    original_calculate = services.calculate_run
    calculation_calls = 0
    save_calls = 0

    def counted_calculation(settings):
        nonlocal calculation_calls
        calculation_calls += 1
        return original_calculate(settings)

    def fail_first_save(*args, **kwargs):
        nonlocal save_calls
        save_calls += 1
        if save_calls == 1:
            raise sqlite3.OperationalError("injected fixture failure")
        return original_save(*args, **kwargs)

    monkeypatch.setattr(services, "calculate_run", counted_calculation)
    monkeypatch.setattr(services.repository, "save_result", fail_first_save)
    response = client.post("/api/experiments/run", headers=headers, json=payload())
    assert response.status_code == 200
    assert response.json["saved"] is False
    assert response.json["retention_seconds"] == 900
    other_headers = authenticated(client, "beta@example.com")
    assert client.post(
        f"/api/experiments/run/{payload()['request_id']}/retry-save",
        headers=other_headers,
        json={},
    ).status_code == 404
    retried = client.post(
        f"/api/experiments/run/{payload()['request_id']}/retry-save",
        headers=headers,
        json={"experiment_name": "Corrected name"},
    )
    assert retried.status_code == 201
    assert retried.json["experiment"]["name"] == "Corrected name"
    assert calculation_calls == 1
    assert save_calls == 2


def test_save_and_failure_status_failures_recover_cached_output_without_recalculation(app, client, tmp_path, monkeypatch):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    original_save = services.repository.save_result
    original_calculate = services.calculate_run
    original_set_status = services.repository.set_request_status
    calculation_calls = 0

    def counted_calculation(settings):
        nonlocal calculation_calls
        calculation_calls += 1
        return original_calculate(settings)

    def fail_save(*_args, **_kwargs):
        raise sqlite3.OperationalError("injected save failure")

    def fail_status(*_args, **_kwargs):
        raise sqlite3.OperationalError("injected status write failure")

    monkeypatch.setattr(services, "calculate_run", counted_calculation)
    monkeypatch.setattr(services.repository, "save_result", fail_save)
    monkeypatch.setattr(services.repository, "set_request_status", fail_status)
    first = client.post("/api/experiments/run", headers=headers, json=payload())
    assert first.status_code == 200
    assert first.json["saved"] is False
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT status FROM run_requests").fetchone()[0] == "running"

    monkeypatch.setattr(services.repository, "save_result", original_save)
    monkeypatch.setattr(services.repository, "set_request_status", original_set_status)
    retried = client.post(
        f"/api/experiments/run/{payload()['request_id']}/retry-save",
        headers=headers,
        json={},
    )
    assert retried.status_code == 201
    assert retried.json["saved"] is True
    assert calculation_calls == 1
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT status FROM run_requests").fetchone()[0] == "completed"
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 1


def test_running_request_without_cached_completed_output_cannot_be_retried(app, client, tmp_path):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    settings, _name, _name_key, request_id, request_hash = services.validate_request(payload())
    with app.app_context():
        repository.begin_request(1, request_id, request_hash, settings["calculation_hash"], app.config["CLOCK"]())

    response = client.post(f"/api/experiments/run/{request_id}/retry-save", headers=headers, json={})
    assert response.status_code == 409
    assert "still running" in response.json["error"]
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT status FROM run_requests").fetchone()[0] == "running"
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 0


def test_calculation_failure_preserves_setup_and_creates_no_completed_record(app, client, tmp_path, monkeypatch):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    monkeypatch.setattr(services, "calculate_run", lambda _settings: (_ for _ in ()).throw(RuntimeError("injected calculation failure")))
    response = client.post("/api/experiments/run", headers=headers, json=payload())
    assert response.status_code == 500
    assert "calculation could not be completed" in response.json["error"]
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 0
        assert connection.execute("SELECT status FROM run_requests").fetchone()[0] == "calculation_failed"


def test_expired_retry_output_reports_expiry_without_recalculation(app, client, tmp_path, monkeypatch):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    original_calculate = services.calculate_run
    calculate_calls = 0
    def counted_calculate(settings):
        nonlocal calculate_calls
        calculate_calls += 1
        return original_calculate(settings)
    monkeypatch.setattr(services, "calculate_run", counted_calculate)
    original_save = services.repository.save_result
    monkeypatch.setattr(services.repository, "save_result", lambda *_args, **_kwargs: (_ for _ in ()).throw(sqlite3.OperationalError("fixture")))
    first = client.post("/api/experiments/run", headers=headers, json=payload())
    assert first.json["saved"] is False
    monkeypatch.setattr(services.repository, "save_result", original_save)
    cache = app.extensions["experiment_output_cache"]
    cache._entries[(1, payload()["request_id"])].expires_at = 0
    retry = client.post(f"/api/experiments/run/{payload()['request_id']}/retry-save", headers=headers, json={})
    assert retry.status_code == 410
    assert "expired" in retry.json["error"]
    assert calculate_calls == 1
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 0


def test_migration_preserves_existing_users_and_sessions(tmp_path):
    database_path = tmp_path / "legacy.sqlite3"
    schema = Path(__file__).resolve().parents[2] / "src" / "strategylab" / "backend" / "schema.sql"
    with sqlite3.connect(database_path) as connection:
        connection.executescript(schema.read_text(encoding="utf-8"))
        connection.execute("PRAGMA user_version = 1")
        connection.execute("INSERT INTO users(email, password_hash, created_at) VALUES ('kept@example.com', 'hash', 1)")
        connection.execute("INSERT INTO sessions(user_id, token_digest, created_at, last_activity, expires_at) VALUES (1, 'digest', 1, 1, 999999)")
    init_database(database_path)
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 3
        assert connection.execute("SELECT email FROM users").fetchone()[0] == "kept@example.com"
        assert connection.execute("SELECT token_digest FROM sessions").fetchone()[0] == "digest"
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 0
    backups = list(tmp_path.glob("legacy.sqlite3.pre-v2-*.bak"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("SELECT email FROM users").fetchone()[0] == "kept@example.com"


def test_failed_migration_rolls_back_and_leaves_v1_database_unchanged(tmp_path, monkeypatch):
    database_path = tmp_path / "migration-failure.sqlite3"
    schema = Path(__file__).resolve().parents[2] / "src" / "strategylab" / "backend" / "schema.sql"
    with sqlite3.connect(database_path) as connection:
        connection.executescript(schema.read_text(encoding="utf-8"))
        connection.execute("PRAGMA user_version = 1")
        connection.execute("INSERT INTO users(email, password_hash, created_at) VALUES ('kept@example.com', 'hash', 1)")
    bad_migration = tmp_path / "bad-migration.sql"
    bad_migration.write_text("CREATE TABLE partial_change (id INTEGER);\nTHIS IS NOT SQL;", encoding="utf-8")
    monkeypatch.setattr("strategylab.backend.db.MIGRATION_PATH", bad_migration)
    try:
        init_database(database_path)
    except sqlite3.OperationalError:
        pass
    else:
        raise AssertionError("The malformed migration should fail.")
    with sqlite3.connect(database_path) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("SELECT email FROM users").fetchone()[0] == "kept@example.com"
        assert connection.execute("SELECT 1 FROM sqlite_master WHERE name='partial_change'").fetchone() is None


def test_atomic_save_rolls_back_all_child_rows_then_can_retry(app, client, tmp_path):
    setup_dataset(app, tmp_path)
    headers = authenticated(client)
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        connection.execute("CREATE TRIGGER fail_value_insert BEFORE INSERT ON experiment_values BEGIN SELECT RAISE(ABORT, 'fixture failure'); END")
    first = client.post("/api/experiments/run", headers=headers, json=payload())
    assert first.status_code == 200
    assert first.json["saved"] is False
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        assert connection.execute("SELECT count(*) FROM experiments").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM experiment_transactions").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM experiment_values").fetchone()[0] == 0
    with sqlite3.connect(app.config["DATABASE_PATH"]) as connection:
        connection.execute("DROP TRIGGER fail_value_insert")
    retried = client.post(f"/api/experiments/run/{payload()['request_id']}/retry-save", headers=headers, json={})
    assert retried.status_code == 201
    assert len(retried.json["experiment"]["daily_values"]) == 3


def test_endpoints_require_authentication_and_reject_malformed_inputs(app, client, tmp_path):
    setup_dataset(app, tmp_path)
    assert client.get("/api/experiments").status_code == 401
    assert client.post("/api/experiments/run", json=payload()).status_code == 401
    headers = authenticated(client)
    assert client.post("/api/experiments/run", headers=headers, json=[]).status_code == 400
    assert client.post("/api/experiments/run", headers=headers, json=payload(starting_balance=True)).status_code == 400
    assert client.post("/api/experiments/run", headers=headers, json=payload(buy_percentage=float("nan"))).status_code == 400
    assert client.post("/api/experiments/run", headers=headers, json=payload(experiment_name=" " )).status_code == 400
    assert client.post("/api/experiments/run", headers=headers, json=payload(strategy="moving_average")).status_code == 400
    assert client.post("/api/experiments/run", headers=headers, json=payload(start_date="2020-01-03", end_date="2020-01-03")).status_code == 400
