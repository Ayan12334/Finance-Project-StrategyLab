from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from pathlib import Path

from strategylab.backend.db import init_database
from strategylab.backend.experiments import repository, services
from strategylab import create_app
from tests.helpers import login_account, register_account


def write_experiment_dataset(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    raw = b'{"test_fixture":"synthetic only"}\n'
    records = []
    for day, opening, closing in [
        ("2020-01-02", 10.0, 12.0),
        ("2020-01-03", 11.0, 8.0),
        ("2020-01-06", 9.0, 15.0),
        ("2020-01-07", 20.0, 22.0),
    ]:
        records.append({
            "date": day, "open": opening, "high": max(opening, closing) + 1,
            "low": min(opening, closing) - 1, "close": closing, "adjclose": closing,
            "volume": 10, "selectable": True,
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
        "selectable_first_record": records[0]["date"], "selectable_last_record": records[-1]["date"],
        "record_counts": {"source_total": 4, "selectable": 4, "context": 0},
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
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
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
