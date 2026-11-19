from __future__ import annotations

import threading
import uuid

from flask import Response, request
import pytest
from werkzeug.serving import make_server

from strategylab import create_app
from tests.helpers import FakeClock


class SessionResponseGate:
    def __init__(self):
        self.lock = threading.Lock()
        self.armed = False
        self.entered = threading.Event()
        self.released = threading.Event()

    def arm(self):
        self.entered.clear()
        self.released.clear()
        with self.lock:
            self.armed = True

    def wait_if_armed(self):
        with self.lock:
            if not self.armed:
                return
            self.armed = False
        self.entered.set()
        self.released.wait(timeout=15)

    def release(self):
        self.released.set()


@pytest.fixture
def browser_clock(tmp_path_factory):
    return FakeClock()


@pytest.fixture
def live_app(tmp_path, browser_clock):
    database_directory = tmp_path / f"browser-db-{uuid.uuid4().hex}"
    database_directory.mkdir()
    database_path = database_directory / "browser.sqlite3"
    app = create_app({"DATABASE_PATH": str(database_path), "CLOCK": browser_clock})
    if app.config["DATABASE_PATH"] != str(database_path):
        raise RuntimeError("Browser tests must use their unique temporary database.")
    app.extensions["session_response_gate"] = SessionResponseGate()

    @app.after_request
    def delay_session_response(response):
        if request.path == "/api/accounts/session":
            app.extensions["session_response_gate"].wait_if_armed()
        return response

    @app.get("/__browser_test/outside")
    def outside_page():
        return Response("<!doctype html><title>Outside page</title><h1>Outside page</h1>", mimetype="text/html")

    return app


@pytest.fixture
def live_server(live_app):
    server = make_server("localhost", 0, live_app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://localhost:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=5)


@pytest.fixture
def session_response_gate(live_app):
    gate = live_app.extensions["session_response_gate"]
    yield gate
    gate.release()


@pytest.fixture
def chrome_context(tmp_path):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(tmp_path / "chrome-profile"),
            channel="chrome",
            headless=True,
            viewport={"width": 1440, "height": 900},
            locale="en-GB",
            args=["--no-first-run", "--disable-default-apps"],
        )
        try:
            yield context
        finally:
            context.close()
