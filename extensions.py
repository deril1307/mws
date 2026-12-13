# type: ignore
import os
import cloudinary
from flask_compress import Compress
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect

from models import db, User, Customer

compress = Compress()
migrate = Migrate()
csrf = CSRFProtect()

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["1000 per hour", "100 per minute"],
    storage_uri="memory://",
    headers_enabled=True,
    retry_after="http-date",
)

login_manager = LoginManager()
login_manager.login_view = "auth.login"
login_manager.login_message = "Silakan login untuk mengakses halaman ini."
login_manager.login_message_category = "info"


@login_manager.user_loader
def load_user(user_id_string):
    """Load User or Customer from Flask-Login session identifier."""
    if not isinstance(user_id_string, str) or "-" not in user_id_string:
        return None
    prefix, raw_id = user_id_string.split("-", 1)
    try:
        entity_id = int(raw_id)
    except ValueError:
        return None

    if prefix == "customer":
        return Customer.query.get(entity_id)
    if prefix == "user":
        return User.query.get(entity_id)
    return None


def configure_cloudinary():
    """Initialize Cloudinary credentials from environment variables."""
    cloudinary.config(
        cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
        api_key=os.getenv("CLOUDINARY_API_KEY"),
        api_secret=os.getenv("CLOUDINARY_API_SECRET"),
        secure=True,
    )


def init_extensions(app):
    """Bind all Flask extensions and external SDKs to the Flask app."""
    compress.init_app(app)
    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    limiter.init_app(app)
    login_manager.init_app(app)
    configure_cloudinary()
