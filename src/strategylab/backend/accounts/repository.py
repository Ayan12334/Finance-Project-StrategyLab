from __future__ import annotations

import sqlite3

from flask import current_app

from strategylab.backend.db import connect_database


def _connect() -> sqlite3.Connection:
    return connect_database(current_app.config["DATABASE_PATH"])


def create_user(email: str, password_hash: str, created_at: float) -> int:
    with _connect() as connection:
        cursor = connection.execute(
            "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
            (email, password_hash, created_at),
        )
        return int(cursor.lastrowid)


def find_user_by_email(email: str) -> sqlite3.Row | None:
    with _connect() as connection:
        return connection.execute(
            "SELECT id, email, password_hash FROM users WHERE email = ? COLLATE BINARY",
            (email,),
        ).fetchone()


def create_session(user_id: int, token_digest: str, now: float, timeout: int) -> None:
    with _connect() as connection:
        connection.execute(
            """INSERT INTO sessions (user_id, token_digest, created_at, last_activity, expires_at)
               VALUES (?, ?, ?, ?, ?)""",
            (user_id, token_digest, now, now, now + timeout),
        )


def find_valid_session(token_digest: str, now: float) -> sqlite3.Row | None:
    with _connect() as connection:
        session = connection.execute(
            """SELECT sessions.id, sessions.user_id, sessions.expires_at, users.email
               FROM sessions JOIN users ON users.id = sessions.user_id
               WHERE sessions.token_digest = ? AND sessions.revoked_at IS NULL""",
            (token_digest,),
        ).fetchone()
        if session is None:
            return None
        if now >= session["expires_at"]:
            connection.execute(
                "UPDATE sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (now, session["id"]),
            )
            return None
        return session


def renew_session(session_id: int, now: float, timeout: int) -> float | None:
    expires_at = now + timeout
    with _connect() as connection:
        cursor = connection.execute(
            """UPDATE sessions SET last_activity = ?, expires_at = ?
               WHERE id = ? AND revoked_at IS NULL AND expires_at > ?""",
            (now, expires_at, session_id, now),
        )
        if cursor.rowcount != 1:
            return None
    return expires_at


def revoke_user_sessions(user_id: int, now: float) -> None:
    with _connect() as connection:
        connection.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (now, user_id),
        )
