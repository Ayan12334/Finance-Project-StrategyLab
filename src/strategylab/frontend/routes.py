from flask import Blueprint, render_template

frontend_blueprint = Blueprint("frontend", __name__)


@frontend_blueprint.get("/")
@frontend_blueprint.get("/login")
@frontend_blueprint.get("/register")
@frontend_blueprint.get("/dashboard")
@frontend_blueprint.get("/strategy-guide")
@frontend_blueprint.get("/create-strategy-ai")
def application_shell():
    return render_template("base.html")
