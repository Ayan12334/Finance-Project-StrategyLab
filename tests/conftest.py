from __future__ import annotations

import pytest

from strategylab import create_app
from tests.helpers import FakeClock


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def app(tmp_path, clock):
    return create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": str(tmp_path / "test.sqlite3"),
            "CLOCK": clock,
        }
    )


@pytest.fixture
def client(app):
    return app.test_client()


