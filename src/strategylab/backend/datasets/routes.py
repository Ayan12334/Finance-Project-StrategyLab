from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from strategylab.backend.datasets.service import (
    DatasetUnavailableError,
    InvalidPeriodError,
    SUPPORTED_DATASETS,
    validate_period,
)
from strategylab.backend.accounts import sessions

datasets_blueprint = Blueprint("datasets", __name__, url_prefix="/api/datasets")


@datasets_blueprint.after_request
def prevent_dataset_response_caching(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response


def _require_session():
    return sessions.current_session(update_activity=False)


def _dataset(dataset_id: str, version: str):
    if (dataset_id, version) not in SUPPORTED_DATASETS:
        if any(supported_id == dataset_id for supported_id, _ in SUPPORTED_DATASETS):
            return None, (jsonify(error="This dataset version is not available. Reset or reselect the available version."), 409)
        return None, (jsonify(error="This ETF is not available."), 404)
    registry = current_app.extensions["dataset_registry"]
    try:
        return registry.load(current_app.config["DATASET_DATA_DIR"]), None
    except DatasetUnavailableError as error:
        return None, (jsonify(error=f"Dataset unavailable: {error}"), 503)


@datasets_blueprint.get("")
def list_datasets():
    if _require_session() is None:
        return jsonify(error="Session expired or invalid."), 401
    try:
        dataset = current_app.extensions["dataset_registry"].load(current_app.config["DATASET_DATA_DIR"])
    except DatasetUnavailableError as error:
        return jsonify(datasets=[{"dataset_id": "iitu-lse", "version": "2020-2024-v1", "name": "IITU — iShares S&P 500 Information Technology Sector UCITS ETF", "available": False, "error": f"Dataset unavailable: {error}"}]), 200
    metadata = dataset.metadata()
    metadata["available"] = True
    return jsonify(datasets=[metadata]), 200


@datasets_blueprint.get("/<dataset_id>/<version>")
def dataset_metadata(dataset_id: str, version: str):
    if _require_session() is None:
        return jsonify(error="Session expired or invalid."), 401
    dataset, error = _dataset(dataset_id, version)
    if error:
        return error
    return jsonify(dataset.metadata()), 200


@datasets_blueprint.get("/<dataset_id>/<version>/prices")
def dataset_prices(dataset_id: str, version: str):
    if _require_session() is None:
        return jsonify(error="Session expired or invalid."), 401
    dataset, error = _dataset(dataset_id, version)
    if error:
        return error
    return jsonify(dataset_id=dataset.dataset_id, version=dataset.version, currency=dataset.currency, records=list(dataset.records)), 200


@datasets_blueprint.post("/<dataset_id>/<version>/period")
def dataset_period(dataset_id: str, version: str):
    if _require_session() is None:
        return jsonify(error="Session expired or invalid."), 401
    dataset, error = _dataset(dataset_id, version)
    if error:
        return error
    if not request.is_json:
        return jsonify(error="Send start_date and end_date as a JSON object."), 400
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="Send start_date and end_date as a JSON object."), 400
    try:
        result = validate_period(dataset, payload.get("start_date"), payload.get("end_date"))
    except InvalidPeriodError as error:
        return jsonify(error=str(error)), 400
    return jsonify(result), 200
