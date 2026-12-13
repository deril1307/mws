from .attachments import attachments_bp
from .auth import auth_bp
from .dashboard import dashboard_bp
from .main import main_bp
from .mws import mws_bp
from .steps import steps_bp
from .strep_control import strep_control_bp
from .stripping import stripping_bp
from .users import users_bp


def register_blueprints(app):
    """Register all application blueprints."""
    for blueprint in (
        main_bp,
        auth_bp,
        dashboard_bp,
        users_bp,
        mws_bp,
        steps_bp,
        stripping_bp,
        attachments_bp,
        strep_control_bp,
    ):
        app.register_blueprint(blueprint)
