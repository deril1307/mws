# type: ignore
from datetime import datetime, timedelta, timezone
from flask import Blueprint, current_app, jsonify, render_template, request
from flask_login import login_required

from extensions import limiter
from models import StaffArea, User, db
from utils.decorators import require_role
from utils.helpers import get_users_from_db

users_bp = Blueprint("users", __name__)


@users_bp.route("/admin/users")
@require_role("admin", "superadmin")
@limiter.limit("25 per minute")
def manage_users():
    users = get_users_from_db()
    active_users_niks = []
    try:
        all_fetched_niks = users.keys()
        five_minutes_ago = datetime.now(timezone.utc) - timedelta(minutes=5)
        active_users_query = User.query.filter(
            User.last_seen.isnot(None), User.last_seen > five_minutes_ago
        ).all()
        active_users_niks = [
            user.nik for user in active_users_query if user.nik in all_fetched_niks
        ]
    except Exception as exc:
        current_app.logger.error(f"Gagal mengambil data pengguna aktif: {exc}")

    return render_template(
        "user-management/manage_user.html",
        users=users,
        active_users_niks=active_users_niks,
    )


@users_bp.route("/users/<nik>")
@login_required
@limiter.limit("25 per minute")
def get_user(nik):
    try:
        user = User.query.filter_by(nik=nik).first()
        if not user:
            return jsonify({"error": "User not found"}), 404
        return jsonify(user.to_dict())
    except Exception as exc:
        current_app.logger.error(f"Error getting user {nik}: {exc}")
        return jsonify({"error": "Database error"}), 500


@users_bp.route("/users", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("35 per minute")
def save_user():
    try:
        req_data = request.get_json() or {}
        nik = req_data.get("nik")
        nik_original = req_data.get("nik_original")
        if not nik:
            return jsonify({"success": False, "error": "NIK tidak boleh kosong."}), 400

        if nik_original:
            user_to_update = User.query.filter_by(nik=nik_original).first()
            if not user_to_update:
                return jsonify({"success": False, "error": "Pengguna tidak ditemukan."}), 404
            if nik != nik_original and User.query.filter_by(nik=nik).first():
                return jsonify({"success": False, "error": f"NIK {nik} sudah ada."}), 400
        else:
            if User.query.filter_by(nik=nik).first():
                return jsonify({"success": False, "error": f"NIK {nik} sudah ada."}), 400
            if not req_data.get("password"):
                return jsonify({"success": False, "error": "Password wajib diisi untuk pengguna baru."}), 400
            user_to_update = User()
            user_to_update.set_password(req_data.get("password"))
            db.session.add(user_to_update)

        user_to_update.nik = nik
        user_to_update.name = req_data.get("name")
        user_to_update.role = req_data.get("role")
        user_to_update.position = req_data.get("position")

        if nik_original and req_data.get("password"):
            user_to_update.set_password(req_data.get("password"))

        if user_to_update.role == "mechanic":
            if not user_to_update.area:
                user_to_update.area = StaffArea(user_id=user_to_update.id)
            user_to_update.area.nik = user_to_update.nik
            user_to_update.area.name = user_to_update.name
            customers_list = req_data.get("assigned_customers", [])
            user_to_update.area.assigned_customers = (
                customers_list if isinstance(customers_list, list) else []
            )
            user_to_update.area.assigned_shop_area = req_data.get("assigned_shop_area")
        elif user_to_update.area:
            db.session.delete(user_to_update.area)

        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error saving user: {exc}", exc_info=True)
        return jsonify({"success": False, "error": str(exc)}), 500


@users_bp.route("/users/<nik>", methods=["DELETE"])
@require_role("admin", "superadmin")
@limiter.limit("25 per minute")
def delete_user(nik):
    try:
        user_to_delete = User.query.filter_by(nik=nik).first()
        if not user_to_delete:
            return jsonify({"success": False, "error": "User not found"}), 404
        db.session.delete(user_to_delete)
        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error deleting user {nik}: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500
