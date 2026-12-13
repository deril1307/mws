from functools import wraps
from flask import flash, redirect, url_for
from flask_login import current_user


def require_role(*roles):
    """Ensure the authenticated user has one of the required roles."""
    def decorator(func):
        @wraps(func)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                return redirect(url_for("auth.login"))
            if getattr(current_user, "role", None) not in roles:
                flash("Akses ditolak!", "error")
                return redirect(url_for("dashboard.dashboard"))
            return func(*args, **kwargs)
        return decorated_function
    return decorator
