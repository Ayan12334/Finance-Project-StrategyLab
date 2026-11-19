from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request
from werkzeug.exceptions import BadRequest

from strategylab.backend.accounts import repository, services, sessions

accounts_blueprint = Blueprint("accounts", __name__, url_prefix="/api/accounts")


@accounts_blueprint.after_request
def prevent_account_response_caching(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response


def _json_object():
    if request.content_length is not None and request.content_length > current_app.config["AUTH_MAX_CONTENT_LENGTH"]:
        return None, (jsonify(error="Authentication request body is too large."), 413)
    if not request.is_json:
        return None, (jsonify(error="Send a JSON object."), 400)
    try:
        payload = request.get_json(silent=False)
    except (BadRequest, ValueError, UnicodeDecodeError):
        return None, (jsonify(error="Authentication request body is malformed."), 400)
    if not isinstance(payload, dict):
        return None, (jsonify(error="Send a JSON object."), 400)
    return payload, None


def _credential_fields(payload: dict, *field_names: str):
    values = []
    for field_name in field_names:
        value = payload.get(field_name)
        if not isinstance(value, str):
            return None, (jsonify(error=f"{field_name} must be text."), 400)
        values.append(value)
    return values, None


def _account_error(error: services.AccountError):
    return jsonify(error=error.message), error.status_code


@accounts_blueprint.post("/register")
def register():
    payload, error = _json_object()
    if error:
        return error
    values, error = _credential_fields(payload, "email", "password", "confirmation")
    if error:
        return error
    try:
        services.register_account(*values)
    except services.AccountError as account_error:
        return _account_error(account_error)
    return jsonify(message="Account created successfully"), 201


@accounts_blueprint.post("/login")
def login():
    payload, error = _json_object()
    if error:
        return error
    values, error = _credential_fields(payload, "email", "password")
    if error:
        return error
    try:
        token, account = services.login_account(*values)
    except services.AccountError as account_error:
        return _account_error(account_error)
    return jsonify(token=token, account=account), 200


@accounts_blueprint.get("/session")
def session_status():
    session = sessions.current_session(update_activity=False)
    if session is None:
        return jsonify(error="Session expired or invalid."), 401
    return jsonify(account={"email": session["email"]}, expires_at=session["expires_at"]), 200


@accounts_blueprint.post("/activity")
def report_activity():
    session = sessions.current_session(update_activity=True)
    if session is None:
        return jsonify(error="Session expired or invalid."), 401
    return jsonify(expires_at=session["expires_at"]), 200


@accounts_blueprint.post("/logout")
def logout():
    session = sessions.current_session(update_activity=False)
    if session is None:
        return jsonify(error="Session expired or invalid."), 401
    repository.revoke_user_sessions(session["user_id"], current_app.config["CLOCK"]())
    return jsonify(message="Logged out"), 200
