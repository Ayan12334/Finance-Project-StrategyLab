from __future__ import annotations

from flask import current_app
from werkzeug.security import check_password_hash, generate_password_hash

from strategylab.backend.accounts import repository, sessions


class AccountError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def validate_email(email: str) -> None:
    if not email:
        raise AccountError("Enter email and password.")
    if len(email) > current_app.config["EMAIL_MAX_LENGTH"]:
        raise AccountError("Email must be 1,024 characters or fewer.")
    if email != email.strip():
        raise AccountError("Remove spaces from the beginning or end of the email.")
    if "@" not in email:
        raise AccountError("Email must contain @.")


def validate_password(password: str, field_name: str = "Password") -> None:
    if not password:
        raise AccountError(f"{field_name} is required.")
    if len(password) > current_app.config["PASSWORD_MAX_LENGTH"]:
        raise AccountError(f"{field_name} must be 4,096 characters or fewer.")


def register_account(email: str, password: str, confirmation: str) -> None:
    validate_email(email)
    validate_password(password)
    validate_password(confirmation, "Re-entered password")
    if password != confirmation:
        raise AccountError("Passwords don't match. Make sure to enter the same password.")

    password_hash = generate_password_hash(password)
    try:
        repository.create_user(email, password_hash, current_app.config["CLOCK"]())
    except Exception as error:
        if "UNIQUE constraint failed: users.email" in str(error):
            raise AccountError("Email already registered.", 409) from error
        raise


def login_account(email: str, password: str) -> tuple[str, dict[str, object]]:
    validate_email(email)
    validate_password(password)
    user = repository.find_user_by_email(email)
    if user is None:
        raise AccountError("Email not registered", 401)
    if not check_password_hash(user["password_hash"], password):
        raise AccountError("Incorrect password", 401)

    token = sessions.create_bearer_token()
    now = current_app.config["CLOCK"]()
    timeout = current_app.config["IDLE_TIMEOUT_SECONDS"]
    repository.create_session(user["id"], sessions.digest_token(token), now, timeout)
    return token, {"email": user["email"], "expires_at": now + timeout}
