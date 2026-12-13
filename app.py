# type: ignore
from datetime import datetime, timezone
from flask import Flask, request
from flask_login import current_user

from config import Config, TEMPLATE_SEARCH_PATHS
from extensions import db, init_extensions
from routes import register_blueprints
from utils.helpers import render_error_page


def create_app(config_class=Config):
    """Application factory for the Maintenance Work Sheet web app."""
    app = Flask(__name__)
    app.jinja_env.loader.searchpath = list(TEMPLATE_SEARCH_PATHS)
    app.config.from_object(config_class)

    init_extensions(app)
    register_blueprints(app)
    register_hooks_and_handlers(app)

    return app


def register_hooks_and_handlers(app):
    """Register request lifecycle hooks, template context processors, and error handlers."""

    @app.context_processor
    def inject_user():
        if current_user.is_authenticated:
            return {"user": current_user.to_dict()}
        return {"user": None}

    @app.before_request
    def update_last_seen():
        if (
            request.endpoint != "static"
            and current_user.is_authenticated
            and hasattr(current_user, "last_seen")
        ):
            current_user.last_seen = datetime.now(timezone.utc)
            db.session.commit()

    for status_code in (403, 404, 429, 500):
        app.register_error_handler(status_code, render_error_page)


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
