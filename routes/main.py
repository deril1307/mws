# type: ignore
from flask import Blueprint, current_app, jsonify, redirect, render_template, url_for
from flask_login import current_user, login_required

from extensions import limiter
from models import MwsPart
from services.dashboard_service import get_distinct_customers, get_distinct_shop_areas

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def home():
    """Render landing page or redirect authenticated users to dashboard."""
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.dashboard"))
    return render_template("home.html")


@main_bp.route("/dashboard-preview")
def dashboard_preview():
    """Render status chart preview partial with all MWS parts."""
    try:
        parts = MwsPart.query.all()
        parts_dict = {part.part_id: part.to_dict() for part in parts}
        return render_template("monitoring/status_chart.html", parts=parts_dict)
    except Exception as exc:
        current_app.logger.error(f"Error rendering dashboard preview: {exc}", exc_info=True)
        return '<div class="error-message">Gagal memuat data dashboard dari server.</div>', 500


@main_bp.route("/profile")
@login_required
@limiter.limit("60 per minute")
def view_profile():
    return render_template("profile/profile.html")


@main_bp.route("/get_all_customers")
@login_required
def get_all_customers():
    try:
        return jsonify({"success": True, "customers": get_distinct_customers()})
    except Exception as exc:
        current_app.logger.error(f"Error fetching unique customers: {exc}")
        return jsonify({"success": False, "error": "Gagal mengambil data customer dari server."}), 500


@main_bp.route("/get_all_shop_areas")
@login_required
def get_all_shop_areas():
    """Mengambil daftar unik semua Shop Area dari database."""
    try:
        return jsonify({"success": True, "shop_areas": get_distinct_shop_areas()})
    except Exception as exc:
        current_app.logger.error(f"Error fetching unique shop areas: {exc}")
        return jsonify({"success": False, "error": "Gagal mengambil data shop area dari server."}), 500
