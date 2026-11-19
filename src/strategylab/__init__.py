from __future__ import annotations

from typing import Any

from flask import Flask, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from strategylab.backend.accounts.routes import accounts_blueprint
from strategylab.backend.datasets.routes import datasets_blueprint
from strategylab.backend.datasets.service import DatasetRegistry
from strategylab.backend.db import init_database
from strategylab.backend.experiments.routes import experiments_blueprint
from strategylab.backend.experiments.services import RunOutputCache
from strategylab.config import Config
from strategylab.frontend.routes import frontend_blueprint


def create_app(test_config: dict[str, Any] | None = None) -> Flask:
    from pathlib import Path

    package_dir = Path(__file__).resolve().parent
    instance_dir = Path(Config.INSTANCE_PATH)
    instance_dir.mkdir(parents=True, exist_ok=True)

    app = Flask(
        __name__,
        instance_path=str(instance_dir),
        template_folder=str(package_dir / "frontend" / "templates"),
        static_folder=str(package_dir / "frontend" / "static"),
        static_url_path="/static",
    )
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    app.register_blueprint(accounts_blueprint)
    app.register_blueprint(datasets_blueprint)
    app.register_blueprint(experiments_blueprint)
    app.register_blueprint(frontend_blueprint)
    app.extensions["dataset_registry"] = DatasetRegistry()
    app.extensions["experiment_output_cache"] = RunOutputCache()

    @app.errorhandler(RequestEntityTooLarge)
    def handle_oversized_request(_error):
        if request.path.startswith("/api/accounts/"):
            return jsonify(error="Authentication request body is too large."), 413
        return jsonify(error="Request body is too large."), 413

    with app.app_context():
        init_database(app.config["DATABASE_PATH"])

    return app
