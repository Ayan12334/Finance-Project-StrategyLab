from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
from dataclasses import dataclass
from typing import Any

from flask import current_app

from strategylab.backend.datasets.service import DatasetUnavailableError, InvalidPeriodError, validate_period
from strategylab.backend.experiments import repository
from strategylab.backend.simulation.buy_and_hold import CALCULATION_VERSION, ENGINE_VERSION, METRIC_DESCRIPTIONS, SimulationInputError, simulate_buy_and_hold
from strategylab.backend.simulation.moving_average import CALCULATION_VERSION as SMA_CALCULATION_VERSION, ENGINE_VERSION as SMA_ENGINE_VERSION, simulate_moving_average_crossover


DATASET_ID = "iitu-lse"
DATASET_VERSION = "2020-2024-v1"
NAME_MAX_LENGTH = 100
REQUEST_ID_PATTERN = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$", re.IGNORECASE)


class ExperimentError(ValueError):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class CachedOutput:
    account_id: int
    request_id: str
    request_hash: str
    calculation_hash: str
    name: str
    name_key: str
    settings: dict[str, Any]
    result: dict[str, Any]
    snapshot_id: str
    expires_at: float


class RunOutputCache:
    """Process-local retry cache: at most 16 outputs and 15 minutes each by default."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._entries: dict[tuple[int, str], CachedOutput] = {}

    def _purge(self, now: float) -> None:
        for key, output in list(self._entries.items()):
            if output.expires_at <= now:
                self._entries.pop(key, None)

    def get(self, account_id: int, request_id: str) -> CachedOutput | None:
        with self._lock:
            now = time.monotonic()
            self._purge(now)
            return self._entries.get((account_id, request_id))

    def put(self, output: CachedOutput) -> None:
        with self._lock:
            now = time.monotonic()
            self._purge(now)
            key = (output.account_id, output.request_id)
            self._entries.pop(key, None)
            max_entries = int(current_app.config["UNSAVED_OUTPUT_MAX_ENTRIES"])
            while len(self._entries) >= max_entries:
                oldest = min(self._entries, key=lambda item: self._entries[item].expires_at)
                self._entries.pop(oldest, None)
            self._entries[key] = output

    def remove(self, account_id: int, request_id: str) -> None:
        with self._lock:
            self._entries.pop((account_id, request_id), None)


def _hash(value: dict[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_name(value: Any) -> tuple[str, str]:
    if not isinstance(value, str):
        raise ExperimentError("Experiment name must be text.")
    if len(value) > NAME_MAX_LENGTH:
        raise ExperimentError("Experiment name must be 100 characters or fewer.")
    key = value.strip().casefold()
    if not key:
        raise ExperimentError("Enter an experiment name.")
    return value, key


def _valid_finite(value: Any, label: str, minimum: float, maximum: float | None = None) -> float:
    try:
        finite = math.isfinite(value)
    except (OverflowError, TypeError):
        finite = False
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not finite:
        raise ExperimentError(f"{label} must be a finite number.")
    number = float(value)
    if number < minimum or (maximum is not None and number > maximum):
        raise ExperimentError(f"{label} must be greater than {minimum:g}" + (f" and at most {maximum:g}." if maximum is not None else "."))
    return number


def validate_request(payload: Any) -> tuple[dict[str, Any], str, str, str, str]:
    if not isinstance(payload, dict):
        raise ExperimentError("Send the experiment as a JSON object.")
    base_fields = {"request_id", "experiment_name", "experiment_type", "dataset_id", "dataset_version", "start_date", "end_date", "starting_balance", "buy_percentage"}
    experiment_type = payload.get("experiment_type", "single")
    if experiment_type not in {"single", "comparison"}:
        raise ExperimentError("Choose a single strategy or comparison experiment.")
    strategies = []
    extra_fields: set[str] = set()
    if experiment_type == "single":
        strategies = [payload.get("strategy")]
        extra_fields.add("strategy")
        if strategies[0] == "moving_average_crossover":
            extra_fields.update({"sell_percentage", "short_window", "long_window"})
    else:
        strategies = [payload.get("strategy_a"), payload.get("strategy_b")]
        extra_fields.update({"strategy_a", "strategy_b"})
        if any(strategy == "moving_average_crossover" for strategy in strategies):
            extra_fields.add("sell_percentage")
        for role, strategy in zip(("a", "b"), strategies):
            if strategy == "moving_average_crossover":
                extra_fields.update({f"short_window_{role}", f"long_window_{role}"})
    expected_fields = base_fields | extra_fields
    if "experiment_type" not in payload:
        expected_fields.remove("experiment_type")
    if set(payload) != expected_fields:
        raise ExperimentError("Experiment fields are missing or include settings that do not apply to the selected strategies.")
    name, name_key = validate_name(payload.get("experiment_name"))
    request_id = payload.get("request_id")
    if not isinstance(request_id, str) or not REQUEST_ID_PATTERN.fullmatch(request_id):
        raise ExperimentError("Experiment request identity is invalid.")
    if any(strategy not in {"buy_and_hold", "moving_average_crossover"} for strategy in strategies):
        raise ExperimentError("Choose Buy and hold or Moving-average crossover for each strategy.")
    if experiment_type == "comparison":
        effective = []
        for role, strategy in zip(("a", "b"), strategies):
            effective.append((strategy, payload.get(f"short_window_{role}"), payload.get(f"long_window_{role}")) if strategy == "moving_average_crossover" else (strategy,))
        if effective[0] == effective[1]:
            raise ExperimentError("Strategy A and Strategy B must use different effective strategies or settings.")
    dataset_id = payload.get("dataset_id")
    version = payload.get("dataset_version")
    if dataset_id != DATASET_ID or version != DATASET_VERSION:
        raise ExperimentError("The selected dataset version is unavailable.", 409)

    balance = _valid_finite(payload.get("starting_balance"), "Starting balance", 0)
    percentage = _valid_finite(payload.get("buy_percentage"), "Buy percentage", 0, 100)
    if percentage == 0:
        raise ExperimentError("Buy percentage must be greater than 0 and at most 100.")
    sell_percentage = None
    if any(strategy == "moving_average_crossover" for strategy in strategies):
        sell_percentage = _valid_finite(payload.get("sell_percentage"), "Sell percentage", 0, 100)
        if sell_percentage == 0:
            raise ExperimentError("Sell percentage must be greater than 0 and at most 100.")
    start_date = payload.get("start_date")
    end_date = payload.get("end_date")
    if not isinstance(start_date, str) or not isinstance(end_date, str):
        raise ExperimentError("Choose valid start and end trading dates.")

    settings = {
        "experiment_type": experiment_type,
        "dataset_id": DATASET_ID,
        "dataset_version": DATASET_VERSION,
        "start_date": start_date,
        "end_date": end_date,
        "starting_balance": float(balance),
        "buy_percentage": float(percentage),
        "fee_percentage": 0.0,
    }
    runs = []
    for index, strategy in enumerate(strategies):
        role = "a" if index == 0 else "b"
        run = {"role": role.upper(), "strategy": strategy, "starting_balance": float(balance), "buy_percentage": float(percentage),
               "sell_percentage": float(sell_percentage) if strategy == "moving_average_crossover" else None}
        if strategy == "moving_average_crossover":
            short_window = payload.get("short_window") if experiment_type == "single" else payload.get(f"short_window_{role}")
            long_window = payload.get("long_window") if experiment_type == "single" else payload.get(f"long_window_{role}")
            if isinstance(short_window, bool) or not isinstance(short_window, int) or short_window < 1:
                raise ExperimentError(f"Strategy {run['role']} short average length must be a positive whole number of trading records.")
            if isinstance(long_window, bool) or not isinstance(long_window, int) or long_window < 1 or short_window >= long_window:
                raise ExperimentError(f"Strategy {run['role']} long average length must be a positive whole number greater than its short length.")
            run.update(short_window=short_window, long_window=long_window, calculation_version=SMA_CALCULATION_VERSION, engine_version=SMA_ENGINE_VERSION)
        else:
            run.update(calculation_version=CALCULATION_VERSION, engine_version=ENGINE_VERSION)
        runs.append(run)
    settings["runs"] = runs
    calculation_hash = _hash(settings)
    request_hash = _hash({"experiment_name": name, **settings})
    settings["calculation_hash"] = calculation_hash
    return settings, name, name_key, request_id, request_hash


def _dataset_for_run():
    registry = current_app.extensions["dataset_registry"]
    try:
        return registry.load(current_app.config["DATASET_DATA_DIR"])
    except DatasetUnavailableError as error:
        raise ExperimentError(f"Dataset unavailable: {error}", 503) from error


def _calculate_runs(settings: dict[str, Any], dataset):
    try:
        validate_period(dataset, settings["start_date"], settings["end_date"])
    except InvalidPeriodError as error:
        raise ExperimentError(str(error), 400) from error
    selected = tuple(
        record for record in dataset.records
        if settings["start_date"] <= record["date"] <= settings["end_date"]
    )
    if len(selected) < 2:
        raise ExperimentError("Choose a period containing at least two trading records.")
    available_through_end = [row for row in dataset.context_records + dataset.records if row["date"] <= settings["end_date"]]
    prior = [row for row in available_through_end if row["date"] < settings["start_date"]]
    outputs = []
    for index, run in enumerate(settings["runs"]):
        role = "A" if index == 0 else "B"
        try:
            if run["strategy"] == "buy_and_hold":
                output = simulate_buy_and_hold(run["starting_balance"], run["buy_percentage"], selected).to_dict()
                output["settings"] = run.copy()
                output["warnings"] = []
            else:
                output = simulate_moving_average_crossover(
                    run["starting_balance"], run["buy_percentage"], run["sell_percentage"],
                    run["short_window"], run["long_window"], prior, selected,
                )
                output["settings"] = run.copy()
        except SimulationInputError as error:
            raise ExperimentError(f"Strategy {role}: {error}", 400) from error
        except Exception as error:
            raise ExperimentError(f"Strategy {role}: its calculation could not be completed.", 500) from error
        output.update({key: run.get(key) for key in ("role", "sell_percentage", "short_window", "long_window", "calculation_version", "engine_version")})
        outputs.append(output)
    result = {"runs": outputs, **{key: outputs[0][key] for key in ("strategy", "metrics", "daily_values", "transactions")}}
    return dataset, result


def calculate_run(settings: dict[str, Any]):
    return _calculate_runs(settings, _dataset_for_run())


def _cache_failed_output(
    account_id: int, request_id: str, request_hash: str, settings: dict[str, Any], name: str,
    name_key: str, result: dict[str, Any], snapshot_id: str,
) -> int:
    ttl = int(current_app.config["UNSAVED_OUTPUT_RETENTION_SECONDS"])
    output = CachedOutput(
        account_id, request_id, request_hash, settings["calculation_hash"], name, name_key,
        settings, result, snapshot_id, time.monotonic() + ttl,
    )
    current_app.extensions["experiment_output_cache"].put(output)
    return ttl


def _save_output(account_id: int, output: CachedOutput, name: str, name_key: str):
    updated_at = current_app.config["CLOCK"]()
    experiment_id = repository.save_result(
        account_id, output.request_id, name, name_key, output.settings, output.result,
        output.snapshot_id, updated_at,
    )
    current_app.extensions["experiment_output_cache"].remove(account_id, output.request_id)
    return repository.get_experiment(account_id, experiment_id)


def run_experiment(account_id: int, payload: Any) -> tuple[dict[str, Any], int]:
    settings, name, name_key, request_id, request_hash = validate_request(payload)
    now = current_app.config["CLOCK"]()
    try:
        existing = repository.begin_request(
            account_id, request_id, request_hash, settings["calculation_hash"], now,
        )
    except repository.RequestConflictError as error:
        raise ExperimentError(str(error), 409) from error

    if existing["status"] == "completed":
        experiment = repository.get_experiment(account_id, existing["experiment_id"]) if existing["experiment_id"] else None
        if experiment is None:
            raise ExperimentError("This request was already completed, but its experiment has since been removed.", 410)
        return {"saved": True, "experiment": experiment}, 200
    if existing["status"] == "running" and not existing.get("created"):
        if existing["request_hash"] != request_hash:
            raise ExperimentError("This request ID was already used with a different payload.", 409)
        if existing["request_hash"] == request_hash and existing["calculation_hash"] == settings["calculation_hash"]:
            cached = current_app.extensions["experiment_output_cache"].get(account_id, request_id)
            if cached:
                return {"saved": False, "request_id": request_id, "result": cached.result, "settings": cached.settings, "retention_seconds": max(0, int(cached.expires_at - time.monotonic())), "warning": "Results are not saved yet."}, 200
        raise ExperimentError("This experiment request is already running. Check history shortly; do not submit it again.", 202)
    if existing["status"] == "save_failed":
        cached = current_app.extensions["experiment_output_cache"].get(account_id, request_id)
        if not cached:
            raise ExperimentError("The temporary calculated output expired. It was not recalculated; start a new experiment.", 410)
        return {"saved": False, "request_id": request_id, "result": cached.result, "settings": cached.settings, "retention_seconds": max(0, int(cached.expires_at - time.monotonic())), "warning": "Results are not saved yet."}, 200
    if existing["status"] == "calculation_failed":
        raise ExperimentError("This request already failed during calculation. Correct the inputs and start a new request.", 409)
    if existing["status"] == "interrupted":
        raise ExperimentError("This request was interrupted by a server restart and was not saved. Start a new experiment.", 409)

    try:
        dataset, result = calculate_run(settings)
    except ExperimentError:
        repository.set_request_status(account_id, request_id, "calculation_failed", current_app.config["CLOCK"]())
        raise
    except Exception as error:
        repository.set_request_status(account_id, request_id, "calculation_failed", current_app.config["CLOCK"]())
        raise ExperimentError("The calculation could not be completed. Correct the inputs and start a new request.", 500) from error
    output = CachedOutput(
        account_id, request_id, request_hash, settings["calculation_hash"], name, name_key,
        settings, result, dataset.snapshot_id, float("inf"),
    )
    try:
        experiment = _save_output(account_id, output, name, name_key)
    except repository.NameConflictError as error:
        ttl = _cache_failed_output(account_id, request_id, request_hash, settings, name, name_key, result, dataset.snapshot_id)
        try:
            repository.set_request_status(account_id, request_id, "save_failed", current_app.config["CLOCK"]())
        except Exception:
            pass
        return {"saved": False, "request_id": request_id, "result": result, "settings": settings, "retention_seconds": ttl, "error": str(error)}, 200
    except Exception as error:
        ttl = _cache_failed_output(account_id, request_id, request_hash, settings, name, name_key, result, dataset.snapshot_id)
        try:
            repository.set_request_status(account_id, request_id, "save_failed", current_app.config["CLOCK"]())
        except Exception:
            pass
        return {"saved": False, "request_id": request_id, "result": result, "settings": settings, "retention_seconds": ttl, "error": "The calculation succeeded, but the results could not be saved. Retry saving the retained output."}, 200
    return {"saved": True, "experiment": experiment}, 201


def retry_saving(account_id: int, request_id: str, payload: Any) -> tuple[dict[str, Any], int]:
    if not isinstance(payload, dict):
        raise ExperimentError("Send a JSON object containing an optional corrected experiment name.")
    record = repository.get_request(account_id, request_id)
    if record is None:
        raise ExperimentError("The experiment request is not available for this account.", 404)
    if record["status"] == "completed":
        experiment = repository.get_experiment(account_id, record["experiment_id"]) if record["experiment_id"] else None
        if experiment is None:
            raise ExperimentError("This experiment was deleted after it was saved.", 410)
        return {"saved": True, "experiment": experiment}, 200
    output = current_app.extensions["experiment_output_cache"].get(account_id, request_id)
    if output is None:
        if record["status"] == "running":
            raise ExperimentError("This request is still running and has no retained completed calculation to save.", 409)
        raise ExperimentError("The temporary calculated output expired. It was not recalculated; start a new experiment.", 410)
    if output.request_hash != record["request_hash"] or output.calculation_hash != record["calculation_hash"]:
        raise ExperimentError("The retained output does not match this request and cannot be saved.", 409)
    if record["status"] == "running":
        repository.mark_cached_output_save_failed(
            account_id, request_id, output.request_hash, output.calculation_hash,
            current_app.config["CLOCK"](),
        )
        record = repository.get_request(account_id, request_id)
        if record is None or record["status"] not in {"save_failed", "completed"}:
            raise ExperimentError("This request is still running and has no confirmed completed calculation to save.", 409)
        if record["status"] == "completed":
            experiment = repository.get_experiment(account_id, record["experiment_id"]) if record["experiment_id"] else None
            if experiment is None:
                raise ExperimentError("This experiment was deleted after it was saved.", 410)
            return {"saved": True, "experiment": experiment}, 200
    elif record["status"] != "save_failed":
        raise ExperimentError("This request has no completed calculation to save.", 409)
    name, name_key = validate_name(payload.get("experiment_name", output.name))
    try:
        experiment = _save_output(account_id, output, name, name_key)
    except repository.NameConflictError as error:
        return {"saved": False, "request_id": request_id, "result": output.result, "settings": output.settings, "retention_seconds": max(0, int(output.expires_at - time.monotonic())), "error": str(error)}, 409
    except Exception:
        return {"saved": False, "request_id": request_id, "result": output.result, "settings": output.settings, "retention_seconds": max(0, int(output.expires_at - time.monotonic())), "error": "The results could not be saved. Retry before the temporary output expires."}, 503
    return {"saved": True, "experiment": experiment}, 201


def format_experiment(experiment: dict[str, Any]) -> dict[str, Any]:
    experiment["metric_descriptions"] = METRIC_DESCRIPTIONS.copy()
    return experiment
