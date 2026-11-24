from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any


SUPPORTED_DATASETS = {("iitu-lse", "2020-2024-v1")}
RAW_FILENAME = "iitu_source_snapshot.private.json"
PREPARED_FILENAME = "iitu-2020-2024.v1.json"
MANIFEST_FILENAME = "manifest.json"


class DatasetUnavailableError(ValueError):
    pass


class InvalidPeriodError(ValueError):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class LoadedDataset:
    dataset_id: str
    version: str
    currency: str
    coverage_start: str
    coverage_end: str
    records: tuple[dict[str, Any], ...]
    context_records: tuple[dict[str, Any], ...]
    warnings: int
    snapshot_id: str
    requested_start: str
    requested_end: str

    @property
    def available_dates(self) -> tuple[str, ...]:
        return tuple(record["date"] for record in self.records)

    def metadata(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "version": self.version,
            "snapshot_id": self.snapshot_id,
            "name": "iShares S&P 500 Information Technology Sector UCITS ETF (IITU.L)",
            "coverage_start": self.coverage_start,
            "coverage_end": self.coverage_end,
            "first_trading_date": self.records[0]["date"],
            "last_trading_date": self.records[-1]["date"],
            "requested_snapshot_period": {
                "start": self.requested_start,
                "end": self.requested_end,
            },
            "trading_record_count": len(self.records),
            "available_dates": list(self.available_dates),
            "currency": self.currency,
            "price_field": "Closing price",
            "source_summary": "Fixed local Yahoo Finance IITU.L snapshot; see dataset manifest for provenance and limitations.",
            "quality_note": f"Historical closing prices; not live quotes or performance results. {self.warnings} records have unresolved high/low-bound inconsistencies; the plotted close values are retained unchanged.",
        }


class DatasetRegistry:
    def __init__(self) -> None:
        self._cache: dict[Path, tuple[tuple[tuple[int, int], ...], LoadedDataset]] = {}

    def load(self, directory: str | Path) -> LoadedDataset:
        base = Path(directory).resolve()
        paths = [base / MANIFEST_FILENAME, base / PREPARED_FILENAME, base / RAW_FILENAME]
        try:
            stats = tuple((path.stat().st_mtime_ns, path.stat().st_size) for path in paths)
        except OSError as error:
            raise DatasetUnavailableError("The private IITU dataset files are missing or unreadable.") from error
        signature = stats
        cached = self._cache.get(base)
        if cached and cached[0] == signature:
            return cached[1]
        dataset = load_dataset_files(base)
        self._cache[base] = (signature, dataset)
        return dataset


def _json_file(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise DatasetUnavailableError(f"Dataset file {path.name} is unreadable or malformed.") from error
    if not isinstance(value, dict):
        raise DatasetUnavailableError(f"Dataset file {path.name} has an invalid structure.")
    return value


def load_dataset_files(directory: Path) -> LoadedDataset:
    manifest_path = directory / MANIFEST_FILENAME
    prepared_path = directory / PREPARED_FILENAME
    raw_path = directory / RAW_FILENAME
    manifest = _json_file(manifest_path)
    prepared = _json_file(prepared_path)
    checksums = manifest.get("checksums")
    if not isinstance(checksums, dict):
        raise DatasetUnavailableError("Dataset manifest is missing checksum information.")
    try:
        if sha256_file(raw_path) != checksums["raw_sha256"] or sha256_file(prepared_path) != checksums["prepared_sha256"]:
            raise DatasetUnavailableError("Dataset checksum validation failed. Restore the fixed local dataset files.")
    except (OSError, KeyError, TypeError) as error:
        raise DatasetUnavailableError("Dataset checksum validation could not be completed.") from error

    expected_id = manifest.get("dataset_id")
    expected_version = manifest.get("version")
    if (expected_id, expected_version) not in SUPPORTED_DATASETS:
        raise DatasetUnavailableError("Dataset manifest has an unsupported ID or version.")
    if prepared.get("dataset_id") != expected_id or prepared.get("version") != expected_version:
        raise DatasetUnavailableError("Prepared data and manifest versions do not match.")
    if prepared.get("schema_version") != 1 or prepared.get("price_currency") != "GBP":
        raise DatasetUnavailableError("Prepared dataset schema or price units are unsupported.")
    if prepared.get("quote_currency") != "GBp" or prepared.get("symbol") != "IITU.L":
        raise DatasetUnavailableError("Prepared dataset source metadata is invalid.")
    if manifest.get("display_currency") != "GBP" or manifest.get("quote_currency") != "GBp":
        raise DatasetUnavailableError("Dataset manifest quote/display units are invalid.")
    if manifest.get("price_transformation") != "All source price fields are multiplied by 0.01 exactly once; volume is unchanged.":
        raise DatasetUnavailableError("Dataset manifest does not record the expected GBP conversion.")
    if manifest.get("selectable_period") != {"start": "2020-01-01", "end": "2024-12-31"}:
        raise DatasetUnavailableError("Dataset manifest selectable period is invalid.")

    rows = prepared.get("records")
    if not isinstance(rows, list) or not rows:
        raise DatasetUnavailableError("Prepared dataset contains no records.")
    selectable: list[dict[str, Any]] = []
    context: list[dict[str, Any]] = []
    bound_warning_dates: list[str] = []
    previous_date: date | None = None
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("date"), str):
            raise DatasetUnavailableError(f"Record {index} has an invalid date structure.")
        try:
            trading_date = date.fromisoformat(row["date"])
        except ValueError as error:
            raise DatasetUnavailableError(f"Record {index} has an invalid ISO date.") from error
        if trading_date.isoformat() != row["date"] or (previous_date and trading_date <= previous_date):
            raise DatasetUnavailableError("Dataset dates must be ISO-formatted, unique, and chronological.")
        previous_date = trading_date
        if not isinstance(row.get("selectable"), bool):
            raise DatasetUnavailableError(f"Record {index} has no valid selectable flag.")
        if any(field not in row for field in ("open", "high", "low", "close", "adjclose", "volume")):
            raise DatasetUnavailableError(f"Record {index} does not match the prepared data schema.")
        for field in ("open", "high", "low", "close", "adjclose"):
            value = row.get(field)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                raise DatasetUnavailableError(f"Record {index} has a malformed {field} value.")
        for field in ("open", "close"):
            value = row.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise DatasetUnavailableError(f"Record {index} is missing a finite positive {field} value.")
        volume = row["volume"]
        if volume is not None and (isinstance(volume, bool) or not isinstance(volume, (int, float)) or not math.isfinite(volume) or volume < 0):
            raise DatasetUnavailableError(f"Record {index} has malformed volume data.")
        if row["selectable"]:
            if trading_date < date(2020, 1, 1) or trading_date > date(2024, 12, 31):
                raise DatasetUnavailableError("Context records cannot be marked selectable.")
            selectable.append({"date": row["date"], "open": float(row["open"]), "close": float(row["close"])})
            if row["high"] is not None and row["low"] is not None and (
                row["high"] + 1e-8 < max(row["open"], row["close"])
                or row["low"] - 1e-8 > min(row["open"], row["close"])
            ):
                bound_warning_dates.append(row["date"])
        elif trading_date >= date(2020, 1, 1):
            raise DatasetUnavailableError("Records inside the selected period must be selectable.")
        else:
            context.append({"date": row["date"], "open": float(row["open"]), "close": float(row["close"])})

    if not selectable or selectable[0]["date"] != manifest.get("selectable_first_record") or selectable[-1]["date"] != manifest.get("selectable_last_record"):
        raise DatasetUnavailableError("Selectable records do not match manifest boundaries.")
    counts = manifest.get("record_counts", {})
    if counts.get("source_total") != len(rows) or counts.get("selectable") != len(selectable) or counts.get("context") != len(rows) - len(selectable):
        raise DatasetUnavailableError("Dataset row counts do not match the manifest.")
    validation = manifest.get("validation", {})
    if validation.get("high_low_bound_warning_count") != len(bound_warning_dates) or validation.get("high_low_bound_warning_dates") != bound_warning_dates:
        raise DatasetUnavailableError("Dataset quality warnings do not match the prepared records.")
    return LoadedDataset(
        dataset_id=expected_id,
        version=expected_version,
        currency="GBP",
        coverage_start=selectable[0]["date"],
        coverage_end=selectable[-1]["date"],
        records=tuple(selectable),
        context_records=tuple(context),
        warnings=int(manifest.get("validation", {}).get("high_low_bound_warning_count", 0)),
        snapshot_id=hashlib.sha256(
            f"{checksums['raw_sha256']}:{checksums['prepared_sha256']}".encode("ascii")
        ).hexdigest(),
        requested_start=manifest["selectable_period"]["start"],
        requested_end=manifest["selectable_period"]["end"],
    )


def validate_period(dataset: LoadedDataset, start_value: Any, end_value: Any) -> dict[str, Any]:
    if not isinstance(start_value, str) or not isinstance(end_value, str):
        raise InvalidPeriodError("Choose valid start and end trading dates.")
    try:
        start = date.fromisoformat(start_value)
        end = date.fromisoformat(end_value)
    except ValueError as error:
        raise InvalidPeriodError("Dates must be valid ISO trading dates.") from error
    if start.isoformat() != start_value or end.isoformat() != end_value:
        raise InvalidPeriodError("Dates must use the YYYY-MM-DD format.")
    available = set(dataset.available_dates)
    if start_value not in available or end_value not in available:
        raise InvalidPeriodError("Start and end must be dates present in the selected dataset.")
    if start >= end:
        raise InvalidPeriodError("Start date must be before end date.")
    count = sum(start_value <= record["date"] <= end_value for record in dataset.records)
    if count < 2:
        raise InvalidPeriodError("Choose a period containing at least two trading records.")
    return {"dataset_id": dataset.dataset_id, "version": dataset.version, "start_date": start_value, "end_date": end_value, "trading_record_count": count, "currency": dataset.currency}
