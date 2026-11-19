from __future__ import annotations


class FakeClock:
    def __init__(self, now: float = 1_800_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def register_account(client, email="student@example.com", password="Riv3r!"):
    return client.post(
        "/api/accounts/register",
        json={"email": email, "password": password, "confirmation": password},
    )


def login_account(client, email="student@example.com", password="Riv3r!"):
    response = client.post("/api/accounts/login", json={"email": email, "password": password})
    return response, response.json.get("token") if response.is_json else None
