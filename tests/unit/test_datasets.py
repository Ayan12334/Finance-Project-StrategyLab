from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from scripts.prepare_iitu_dataset import DatasetPreparationError, prepare_snapshot

from strategylab.backend.datasets.service import (
    DatasetRegistry,
    InvalidPeriodError,
    load_dataset_files,
    validate_period,
)
from tests.helpers import login_account, register_account


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
PRIVATE_DATA_DIR = REPOSITORY_ROOT / "data" / "private" / "iitu"


def _write_dataset(directory: Path, records: list[dict]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    raw_bytes = b'{"fixture":"synthetic test data only"}\n'
    raw_path = directory / "iitu_source_snapshot.private.json"
    prepared_path = directory / "iitu-2020-2024.v1.json"
    manifest_path = directory / "manifest.json"
    raw_path.write_bytes(raw_bytes)
    prepared = {
        "dataset_id": "iitu-lse",
        "version": "2020-2024-v1",
        "schema_version": 1,
        "symbol": "IITU.L",
        "quote_currency": "GBp",
        "price_currency": "GBP",
        "timezone": "Europe/London",
        "records": records,
    }
    prepared_bytes = (json.dumps(prepared, separators=(",", ":")) + "\n").encode()
    prepared_path.write_bytes(prepared_bytes)
    manifest = {
        "dataset_id": "iitu-lse",
        "version": "2020-2024-v1",
        "display_currency": "GBP",
        "quote_currency": "GBp",
        "price_transformation": "All source price fields are multiplied by 0.01 exactly once; volume is unchanged.",
        "selectable_period": {"start": "2020-01-01", "end": "2024-12-31"},
        "selectable_first_record": next(row["date"] for row in records if row["selectable"]),
        "selectable_last_record": next(row["date"] for row in reversed(records) if row["selectable"]),
        "record_counts": {
            "source_total": len(records),
            "selectable": sum(row["selectable"] for row in records),
            "context": sum(not row["selectable"] for row in records),
        },
        "validation": {"high_low_bound_warning_count": 0, "high_low_bound_warning_dates": []},
        "checksums": {
            "raw_sha256": hashlib.sha256(raw_bytes).hexdigest(),
            "prepared_sha256": hashlib.sha256(prepared_bytes).hexdigest(),
        },
    }
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def _row(day: str, selectable: bool, close: float) -> dict:
    return {
        "date": day,
        "open": close - 0.1,
        "high": close + 0.2,
        "low": close - 0.2,
        "close": close,
        "adjclose": close,
        "volume": 100,
        "selectable": selectable,
    }


@pytest.fixture
def synthetic_dataset(tmp_path):
    directory = tmp_path / "synthetic-private-data"
    records = [
        _row("2019-12-31", False, 1.0),
        _row("2020-01-02", True, 1.1),
        _row("2020-01-06", True, 1.2),
        _row("2024-12-31", True, 1.3),
    ]
    _write_dataset(directory, records)
    return directory, records


def test_real_private_snapshot_preparation_records_counts_units_and_warnings(tmp_path):
    source = PRIVATE_DATA_DIR / "iitu_source_snapshot.private.json"
    if not source.is_file():
        pytest.skip("Private market snapshot is not present in this checkout.")
    from scripts.prepare_iitu_dataset import prepare_files

    manifest = prepare_files(source, tmp_path / "prepared-private-copy")
    assert manifest["record_counts"] == {"source_total": 1515, "selectable": 1262, "context": 253}
    assert manifest["validation"]["high_low_bound_warning_count"] == 31
    prepared = json.loads((tmp_path / "prepared-private-copy" / "iitu-2020-2024.v1.json").read_text())
    records = prepared["records"]
    selected = [row for row in records if row["selectable"]]
    context = [row for row in records if not row["selectable"]]
    original = json.loads(source.read_text(encoding="utf-8"))["chart"]["result"][0]
    source_dates = [datetime.fromtimestamp(value, timezone.utc).date().isoformat() for value in original["timestamp"]]
    first_index = source_dates.index(selected[0]["date"])
    last_index = source_dates.index(selected[-1]["date"])
    source_close = original["indicators"]["quote"][0]["close"]
    source_open = original["indicators"]["quote"][0]["open"]
    assert len(context) == 253
    assert selected[0]["date"] == "2020-01-02"
    assert selected[-1]["date"] == "2024-12-31"
    assert selected[0]["close"] == pytest.approx(source_close[first_index] * 0.01)
    assert selected[0]["open"] == pytest.approx(source_open[first_index] * 0.01)
    assert selected[-1]["close"] == pytest.approx(source_close[last_index] * 0.01)
    assert all(day["date"] < "2020-01-01" for day in context)
    assert manifest["checksums"]["raw_sha256"] == "eb19043a312e469bf472b1e4bdf16538399ae3f8ebe49812603f58d2d4aa5dac"
    loaded = DatasetRegistry().load(PRIVATE_DATA_DIR)
    assert len(loaded.records) == 1262
    assert loaded.warnings == 31


def test_prepare_snapshot_requires_explicit_units_and_keeps_context_separate():
    timestamps = [
        int(datetime.fromisoformat(f"{day}T08:00:00+00:00").timestamp())
        for day in ("2019-12-31", "2020-01-02", "2024-12-31")
    ]
    snapshot = {
        "chart": {
            "result": [{
                "meta": {"symbol": "IITU.L", "currency": "GBp", "exchangeTimezoneName": "Europe/London"},
                "timestamp": timestamps,
                "indicators": {
                    "quote": [{"open": [100, 110, 120], "high": [101, 112, 122], "low": [99, 109, 119], "close": [100.5, 111.25, 121.5], "volume": [10, 11, 12]}],
                    "adjclose": [{"adjclose": [100.5, 111.25, 121.5]}],
                },
            }],
            "error": None,
        }
    }
    prepared, manifest = prepare_snapshot(snapshot, "2026-11-19T12:00:00+00:00")
    assert [row["selectable"] for row in prepared["records"]] == [False, True, True]
    assert prepared["records"][1]["close"] == pytest.approx(1.1125)
    assert prepared["records"][1]["adjclose"] == pytest.approx(1.1125)
    assert prepared["records"][1]["volume"] == 11
    assert manifest["record_counts"] == {"source_total": 3, "selectable": 2, "context": 1}

    snapshot["chart"]["result"][0]["meta"]["currency"] = "USD"
    with pytest.raises(DatasetPreparationError, match="currency"):
        prepare_snapshot(snapshot, "2026-11-19T12:00:00+00:00")


@pytest.mark.parametrize("bad_kind", ["duplicate", "missing_close", "wrong_order", "nonfinite"])
def test_prepare_snapshot_rejects_duplicate_bad_required_or_unsorted_records(bad_kind):
    timestamps = [
        int(datetime.fromisoformat(f"{day}T08:00:00+00:00").timestamp())
        for day in ("2020-01-02", "2020-01-06")
    ]
    if bad_kind == "duplicate":
        timestamps[1] = timestamps[0]
    if bad_kind == "wrong_order":
        timestamps.reverse()
    close_values = [100, 101]
    if bad_kind == "missing_close":
        close_values[1] = None
    if bad_kind == "nonfinite":
        close_values[1] = math.inf
    snapshot = {
        "chart": {
            "result": [{
                "meta": {"symbol": "IITU.L", "currency": "GBp", "exchangeTimezoneName": "Europe/London"},
                "timestamp": timestamps,
                "indicators": {
                    "quote": [{"open": [99, 100], "high": [102, 103], "low": [98, 99], "close": close_values, "volume": [10, 10]}],
                    "adjclose": [{"adjclose": [100, 101]}],
                },
            }],
            "error": None,
        }
    }
    with pytest.raises(DatasetPreparationError):
        prepare_snapshot(snapshot, "2026-11-19T12:00:00+00:00")


def test_loader_validates_private_hashes_and_excludes_context(synthetic_dataset):
    directory, _records = synthetic_dataset
    dataset = load_dataset_files(directory)
    assert [record["date"] for record in dataset.records] == ["2020-01-02", "2020-01-06", "2024-12-31"]
    assert len(dataset.available_dates) == 3
    assert "2019-12-31" not in dataset.available_dates

    prepared_path = directory / "iitu-2020-2024.v1.json"
    prepared_path.write_text(prepared_path.read_text().replace('"close":1.1', '"close":1.11'))
    with pytest.raises(ValueError, match="checksum"):
        DatasetRegistry().load(directory)


def test_loader_rejects_corrupt_structure_and_invalid_records(synthetic_dataset, tmp_path):
    directory, records = synthetic_dataset
    records[1]["close"] = None
    _write_dataset(tmp_path / "missing-close", records)
    with pytest.raises(ValueError, match="positive close"):
        load_dataset_files(tmp_path / "missing-close")

    records[1]["close"] = 1.2
    records[2]["date"] = "2020-01-02"
    _write_dataset(tmp_path / "duplicate", records)
    with pytest.raises(ValueError, match="unique"):
        load_dataset_files(tmp_path / "duplicate")


def test_period_validation_requires_real_dates_order_and_two_records(synthetic_dataset):
    directory, _records = synthetic_dataset
    dataset = DatasetRegistry().load(directory)
    assert validate_period(dataset, "2020-01-02", "2020-01-06")["trading_record_count"] == 2
    for start, end in [
        ("2020-01-03", "2020-01-06"),
        ("2019-12-31", "2020-01-06"),
        ("2020-01-06", "2020-01-02"),
        ("2020-01-02", "2020-01-02"),
        ("2020-1-02", "2020-01-06"),
    ]:
        with pytest.raises(InvalidPeriodError):
            validate_period(dataset, start, end)


def test_dataset_routes_require_session_and_validate_version_and_period(app, client, synthetic_dataset, clock):
    app.config["DATASET_DATA_DIR"] = str(synthetic_dataset[0])
    assert client.get("/api/datasets").status_code == 401
    assert client.get("/api/datasets/iitu-lse/2020-2024-v1").status_code == 401
    assert client.get("/api/datasets/iitu-lse/2020-2024-v1/prices").status_code == 401
    assert client.post("/api/datasets/iitu-lse/2020-2024-v1/period", json={}).status_code == 401
    register_account(client)
    _, token = login_account(client)
    headers = {"Authorization": f"Bearer {token}"}
    before = clock()

    catalog = client.get("/api/datasets", headers=headers)
    assert catalog.status_code == 200
    assert catalog.headers["Cache-Control"] == "no-store"
    assert catalog.json["datasets"][0]["available_dates"] == ["2020-01-02", "2020-01-06", "2024-12-31"]
    assert clock() == before
    assert client.get("/api/datasets/iitu-lse/2020-2024-v1", headers=headers).status_code == 200
    metadata = client.get("/api/datasets/iitu-lse/2020-2024-v1", headers=headers).json
    assert metadata["coverage_start"] == "2020-01-02"
    assert metadata["coverage_end"] == "2024-12-31"
    assert metadata["requested_snapshot_period"] == {"start": "2020-01-01", "end": "2024-12-31"}
    prices = client.get("/api/datasets/iitu-lse/2020-2024-v1/prices", headers=headers)
    assert prices.status_code == 200
    assert prices.json["records"][0] == {"date": "2020-01-02", "open": 1.0, "close": 1.1}
    assert client.get("/api/datasets/iitu-lse/wrong-version", headers=headers).status_code == 409
    assert client.get("/api/datasets/arbitrary/2020-2024-v1", headers=headers).status_code == 404

    valid = client.post("/api/datasets/iitu-lse/2020-2024-v1/period", headers=headers, json={"start_date": "2020-01-02", "end_date": "2020-01-06"})
    assert valid.status_code == 200
    assert valid.json["trading_record_count"] == 2
    assert client.post("/api/datasets/iitu-lse/2020-2024-v1/period", headers=headers, json={"start_date": "2020-01-03", "end_date": "2020-01-06"}).status_code == 400
    assert client.post("/api/datasets/iitu-lse/2020-2024-v1/period", headers=headers, json={"start_date": "2020-01-06", "end_date": "2020-01-02"}).status_code == 400
    assert client.post("/api/datasets/iitu-lse/2020-2024-v1/period", headers=headers, data="[]", content_type="application/json").status_code == 400


def test_unavailable_dataset_is_reported_without_synthetic_fallback(client, app, tmp_path):
    app.config["DATASET_DATA_DIR"] = str(tmp_path / "missing")
    register_account(client)
    _, token = login_account(client)
    response = client.get("/api/datasets", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json["datasets"][0]["available"] is False
    assert "Dataset unavailable" in response.json["datasets"][0]["error"]


def test_gitignore_covers_private_dataset_paths_before_real_files_are_stored():
    ignore_path = REPOSITORY_ROOT / ".gitignore"
    ignore_text = ignore_path.read_text(encoding="utf-8")
    assert "/data/private/" in ignore_text


def test_dashboard_uses_local_chart_and_calendar_assets(client):
    response = client.get("/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "/static/vendor/plotly-4.3.0.min.js" in body
    assert "/static/vendor/flatpickr-4.6.13.min.js" in body
    assert "https://cdn." not in body
    for asset in ("plotly-4.3.0.min.js", "flatpickr-4.6.13.min.js", "flatpickr-4.6.13.min.css"):
        assert client.get(f"/static/vendor/{asset}").status_code == 200
    assert "sendChartToCloud" in (REPOSITORY_ROOT / "src/strategylab/frontend/static/js/price_chart.js").read_text(encoding="utf-8")
