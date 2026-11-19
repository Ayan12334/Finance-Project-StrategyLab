from __future__ import annotations

from flask import Blueprint, jsonify, request

from strategylab.backend.accounts import sessions
from strategylab.backend.experiments import repository, services


experiments_blueprint = Blueprint("experiments", __name__, url_prefix="/api/experiments")


@experiments_blueprint.after_request
def prevent_experiment_response_caching(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response


def _current_account():
    return sessions.current_session(update_activity=False)


def _json_object():
    if not request.is_json:
        return None, (jsonify(error="Send a JSON object."), 400)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None, (jsonify(error="Send a JSON object."), 400)
    return payload, None


def _service_error(error: services.ExperimentError):
    return jsonify(error=error.message), error.status_code


@experiments_blueprint.post("/run")
def run_experiment():
    account = _current_account()
    if account is None:
        return jsonify(error="Session expired or invalid."), 401
    payload, error = _json_object()
    if error:
        return error
    try:
        response, status = services.run_experiment(account["user_id"], payload)
        return jsonify(response), status
    except services.ExperimentError as run_error:
        return _service_error(run_error)


@experiments_blueprint.post("/run/<request_id>/retry-save")
def retry_save(request_id: str):
    account = _current_account()
    if account is None:
        return jsonify(error="Session expired or invalid."), 401
    payload, error = _json_object()
    if error:
        return error
    try:
        response, status = services.retry_saving(account["user_id"], request_id, payload)
        return jsonify(response), status
    except services.ExperimentError as retry_error:
        return _service_error(retry_error)


@experiments_blueprint.get("")
def list_experiments():
    account = _current_account()
    if account is None:
        return jsonify(error="Session expired or invalid."), 401
    search = request.args.get("search", "")
    category = request.args.get("filter", "all")
    sort = request.args.get("sort", "newest")
    if len(search) > 100:
        return jsonify(error="Search must be 100 characters or fewer."), 400
    try:
        experiments = repository.list_experiments(account["user_id"], search, category, sort)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(experiments=experiments, account_count=repository.count_experiments(account["user_id"])), 200


@experiments_blueprint.get("/requests/<request_id>")
def run_request_status(request_id: str):
    account = _current_account()
    if account is None:
        return jsonify(error="Session expired or invalid."), 401
    record = repository.get_request(account["user_id"], request_id)
    if record is None:
        return jsonify(error="This experiment request is no longer available in your account."), 404
    return jsonify(status=record["status"], experiment_id=record["experiment_id"]), 200


@experiments_blueprint.get("/<int:experiment_id>")
def read_experiment(experiment_id: int):
    account = _current_account()
    if account is None:
        return jsonify(error="Session expired or invalid."), 401
    experiment = repository.get_experiment(account["user_id"], experiment_id)
    if experiment is None:
        return jsonify(error="This experiment is no longer available in your account."), 404
    return jsonify(experiment=services.format_experiment(experiment)), 200


@experiments_blueprint.patch("/<int:experiment_id>/name")
def rename_experiment(experiment_id: int):
    account = _current_account()
    if account is None:
        return jsonify(error="Session expired or invalid."), 401
    payload, error = _json_object()
    if error:
        return error
    try:
        name, name_key = services.validate_name(payload.get("name"))
        changed = repository.rename_experiment(account["user_id"], experiment_id, name, name_key)
    except services.ExperimentError as validation_error:
        return _service_error(validation_error)
    except repository.NameConflictError as conflict:
        return jsonify(error=str(conflict)), 409
    if not changed:
        return jsonify(error="This experiment is no longer available in your account."), 404
    experiment = repository.get_experiment(account["user_id"], experiment_id)
    return jsonify(experiment=experiment), 200


@experiments_blueprint.delete("/<int:experiment_id>")
def delete_experiment(experiment_id: int):
    account = _current_account()
    if account is None:
        return jsonify(error="Session expired or invalid."), 401
    if not repository.delete_experiment(account["user_id"], experiment_id):
        return jsonify(error="This experiment is no longer available in your account."), 404
    return jsonify(message="Experiment deleted."), 200
