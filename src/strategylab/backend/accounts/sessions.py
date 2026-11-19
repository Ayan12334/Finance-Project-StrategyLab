from __future__ import annotations

import hashlib
import re
import secrets

from flask import current_app, request

from strategylab.backend.accounts import repository

TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$", re.ASCII)


def create_bearer_token() -> str:
    return secrets.token_urlsafe(32)


def digest_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def bearer_token_from_request() -> str | None:
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    token = header[7:]
    if TOKEN_PATTERN.fullmatch(token) is None:
        return None
    return token


def current_session(update_activity: bool = False):
    token = bearer_token_from_request()
    if token is None:
        return None
    now = current_app.config["CLOCK"]()
    session = repository.find_valid_session(digest_token(token), now)
    if session is None:
        return None
    expires_at = session["expires_at"]
    if update_activity:
        expires_at = repository.renew_session(
            session["id"], now, current_app.config["IDLE_TIMEOUT_SECONDS"]
        )
        if expires_at is None:
            return None
    return {"id": session["id"], "user_id": session["user_id"], "email": session["email"], "expires_at": expires_at}
