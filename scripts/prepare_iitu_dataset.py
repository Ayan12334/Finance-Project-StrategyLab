from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


DATASET_ID = "iitu-lse"
DATASET_VERSION = "2020-2024-v1"
SOURCE_URL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/IITU.L?"
    "period1=1546300800&period2=1735689600&interval=1d&events=div%2Csplits"
)
SELECTABLE_START = date(2020, 1, 1)
SELECTABLE_END = date(2024, 12, 31)
PRICE_FIELDS = ("open", "high", "low", "close", "adjclose")
QUOTE_FIELDS = ("open", "high", "low", "close", "volume")
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


class DatasetPreparationError(ValueError):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _finite_number(value: Any, field: str, index: int) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DatasetPreparationError(f"{field}[{index}] is not a number.")
    number = float(value)
    if not math.isfinite(number):
        raise DatasetPreparationError(f"{field}[{index}] is not finite.")
    return number


def prepare_snapshot(snapshot: dict[str, Any], prepared_at: str) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        result = snapshot["chart"]["result"][0]
        metadata = result["meta"]
        timestamps = result["timestamp"]
        quote = result["indicators"]["quote"][0]
        adjusted = result["indicators"]["adjclose"][0]["adjclose"]
    except (KeyError, IndexError, TypeError) as error:
        raise DatasetPreparationError("Snapshot is missing required chart fields.") from error

    if metadata.get("symbol") != "IITU.L":
        raise DatasetPreparationError("Snapshot symbol must be IITU.L.")
    if metadata.get("currency") != "GBp":
        raise DatasetPreparationError("Snapshot currency must explicitly be GBp.")
    if metadata.get("exchangeTimezoneName") != "Europe/London":
        raise DatasetPreparationError("Snapshot timezone must be Europe/London.")
    if not isinstance(timestamps, list) or not timestamps:
        raise DatasetPreparationError("Snapshot timestamps must be a non-empty list.")

    for field in QUOTE_FIELDS:
        if not isinstance(quote.get(field), list) or len(quote[field]) != len(timestamps):
            raise DatasetPreparationError(f"Quote field {field} does not match timestamp count.")
    if not isinstance(adjusted, list) or len(adjusted) != len(timestamps):
        raise DatasetPreparationError("Adjusted-close field does not match timestamp count.")

    raw_rows: list[dict[str, Any]] = []
    dates: list[str] = []
    for index, timestamp in enumerate(timestamps):
        if isinstance(timestamp, bool) or not isinstance(timestamp, int):
            raise DatasetPreparationError(f"timestamp[{index}] is not an integer.")
        # Yahoo's daily LSE timestamps are at 08:00 UTC; the UTC date is the
        # London trading date across both GMT and BST.
        trading_date = datetime.fromtimestamp(timestamp, timezone.utc).date()
        date_text = trading_date.isoformat()
        if dates and date_text <= dates[-1]:
            raise DatasetPreparationError("Source dates must be unique and chronological.")
        dates.append(date_text)
        row: dict[str, Any] = {"date": date_text}
        for field in QUOTE_FIELDS:
            value = quote[field][index]
            if value is None and field in ("high", "low", "volume"):
                row[field] = None
                continue
            number = _finite_number(value, field, index)
            if field in ("open", "close") and number <= 0:
                raise DatasetPreparationError(f"{field}[{index}] must be positive.")
            row[field] = number * 0.01 if field != "volume" else number
        adjusted_close = adjusted[index]
        row["adjclose"] = (
            None if adjusted_close is None else _finite_number(adjusted_close, "adjclose", index) * 0.01
        )
        row["selectable"] = SELECTABLE_START <= trading_date <= SELECTABLE_END
        raw_rows.append(row)

    selectable_rows = [row for row in raw_rows if row["selectable"]]
    context_rows = [row for row in raw_rows if not row["selectable"] and row["date"] < SELECTABLE_START.isoformat()]
    if not selectable_rows or not context_rows:
        raise DatasetPreparationError("Snapshot must contain both selectable and earlier context records.")
    if selectable_rows[0]["date"] != "2020-01-02" or selectable_rows[-1]["date"] != "2024-12-31":
        raise DatasetPreparationError("Selectable period boundaries do not match the agreed snapshot.")
    if len(context_rows) != len(raw_rows) - len(selectable_rows):
        raise DatasetPreparationError("Snapshot contains records outside the agreed context and selectable periods.")

    warnings = []
    for row in selectable_rows:
        if row["high"] is not None and row["low"] is not None and (
            row["high"] + 1e-8 < max(row["open"], row["close"])
            or row["low"] - 1e-8 > min(row["open"], row["close"])
        ):
            warnings.append(row["date"])

    prepared = {
        "dataset_id": DATASET_ID,
        "version": DATASET_VERSION,
        "schema_version": 1,
        "symbol": metadata["symbol"],
        "quote_currency": metadata["currency"],
        "price_currency": "GBP",
        "timezone": metadata["exchangeTimezoneName"],
        "records": raw_rows,
    }
    manifest = {
        "dataset_id": DATASET_ID,
        "version": DATASET_VERSION,
        "schema_version": 1,
        "source_identifier": "Yahoo Finance chart snapshot for IITU.L",
        "source_url": SOURCE_URL,
        "recorded_retrieval_time": None,
        "retrieval_time_note": "Retrieval timestamp was not present in the source JSON; REPORT_NOTES.md records capture on 19 November 2026.",
        "prepared_at": prepared_at,
        "selectable_period": {"start": "2020-01-01", "end": "2024-12-31"},
        "selectable_first_record": selectable_rows[0]["date"],
        "selectable_last_record": selectable_rows[-1]["date"],
        "quote_currency": "GBp",
        "display_currency": "GBP",
        "price_transformation": "All source price fields are multiplied by 0.01 exactly once; volume is unchanged.",
        "close_field": "close",
        "adjustment_basis": "Source close is plotted. Adjusted close is retained separately; the provider adjustment basis and independent accuracy are not established.",
        "record_counts": {
            "source_total": len(raw_rows),
            "selectable": len(selectable_rows),
            "context": len(context_rows),
        },
        "validation": {
            "chronological_unique_dates": True,
            "required_open_close_finite_positive": True,
            "high_low_bound_warning_count": len(warnings),
            "high_low_bound_warning_dates": warnings,
            "warning_note": "High/low bounds fail to enclose open/close on these selectable records. Values are retained unchanged; cause is unresolved.",
        },
        "checksums": {},
    }
    return prepared, manifest


def prepare_files(source_path: Path, output_dir: Path) -> dict[str, Any]:
    if not source_path.is_file():
        raise DatasetPreparationError(f"Source snapshot was not found: {source_path}")
    output_dir = output_dir.resolve()
    private_root = (REPOSITORY_ROOT / "data" / "private").resolve()
    try:
        output_dir.relative_to(REPOSITORY_ROOT)
        inside_repository = True
    except ValueError:
        inside_repository = False
    if inside_repository:
        try:
            output_dir.relative_to(private_root)
        except ValueError as error:
            raise DatasetPreparationError("Market files may only be written inside the ignored data/private directory.") from error
        ignored_path = output_dir / "iitu_source_snapshot.private.json"
        relative_ignored_path = ignored_path.relative_to(REPOSITORY_ROOT)
        ignore_check = subprocess.run(
            ["git", "-C", str(REPOSITORY_ROOT), "check-ignore", "--quiet", "--no-index", str(relative_ignored_path)],
            check=False,
            capture_output=True,
        )
        if ignore_check.returncode != 0:
            raise DatasetPreparationError("The raw dataset output is not Git-ignored; no market records were copied.")
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_copy = output_dir / "iitu_source_snapshot.private.json"
    prepared_path = output_dir / "iitu-2020-2024.v1.json"
    manifest_path = output_dir / "manifest.json"

    try:
        snapshot = json.loads(source_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise DatasetPreparationError("Source snapshot is not valid UTF-8 JSON.") from error

    prepared_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    prepared, manifest = prepare_snapshot(snapshot, prepared_at)
    shutil.copyfile(source_path, raw_copy)
    prepared_bytes = (json.dumps(prepared, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    prepared_path.write_bytes(prepared_bytes)
    manifest["checksums"] = {
        "raw_sha256": sha256_file(raw_copy),
        "prepared_sha256": hashlib.sha256(prepared_bytes).hexdigest(),
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare the private fixed IITU historical dataset.")
    parser.add_argument("source", type=Path, help="Path to the original private Yahoo Finance snapshot JSON")
    parser.add_argument("output_dir", type=Path, help="Private output directory, which must be Git-ignored")
    arguments = parser.parse_args()
    manifest = prepare_files(arguments.source, arguments.output_dir)
    print(json.dumps({"record_counts": manifest["record_counts"], "validation": manifest["validation"], "checksums": manifest["checksums"]}, indent=2))


if __name__ == "__main__":
    main()
