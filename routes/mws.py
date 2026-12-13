# type: ignore
from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from flask_wtf.csrf import validate_csrf
from sqlalchemy.exc import IntegrityError
from wtforms import ValidationError

from config.constants import VALID_SIGN_TYPES
from extensions import limiter
from models import MwsPart, MwsStep, User, db
from services.mws_service import (
    apply_mws_updates,
    apply_signature,
    build_paginated_mws_query,
    build_print_mws_data,
    clear_signature,
    create_mws_with_steps,
    duplicate_mws_with_steps,
)
from utils.decorators import require_role
from utils.helpers import (
    get_users_from_db,
    is_mechanic_on_active_step,
    parse_date_string,
)

mws_bp = Blueprint("mws", __name__)


@mws_bp.route("/api/mws-paginated")
@login_required
@limiter.limit("120 per minute")
def get_mws_paginated():
    try:
        page = request.args.get("page", 1, type=int)
        per_page = 50
        search_query = request.args.get("q", "", type=str).strip()
        status_filter = request.args.get("status", "", type=str)
        customers_filter = [c for c in request.args.get("customers", "", type=str).split(",") if c]
        shop_areas_filter = [s for s in request.args.get("shop_areas", "", type=str).split(",") if s]

        ordered_query = build_paginated_mws_query(
            current_user,
            search_query=search_query,
            status_filter=status_filter,
            customers_filter=customers_filter,
            shop_areas_filter=shop_areas_filter,
        )
        pagination = ordered_query.paginate(page=page, per_page=per_page, error_out=False)
        parts_data = [part.to_dict() for part in pagination.items]

        return jsonify(
            {
                "success": True,
                "parts": parts_data,
                "meta": {
                    "page": pagination.page,
                    "per_page": pagination.per_page,
                    "total_pages": pagination.pages,
                    "total_items": pagination.total,
                    "has_next": pagination.has_next,
                    "has_prev": pagination.has_prev,
                },
            }
        )
    except Exception as exc:
        current_app.logger.error(f"Error di API /api/mws-paginated: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan internal pada server."}), 500


@mws_bp.route("/api/get_job_types")
@login_required
def get_job_types():
    """Mengambil daftar unik semua Jenis Pekerjaan dari database."""
    try:
        job_types_tuples = db.session.query(MwsPart.jobType).distinct().order_by(MwsPart.jobType).all()
        all_job_types = [item[0] for item in job_types_tuples if item[0]]
        return jsonify({"success": True, "job_types": all_job_types})
    except Exception as exc:
        current_app.logger.error(f"Gagal mengambil job_types untuk API: {exc}")
        return jsonify({"success": False, "error": "Gagal mengambil data dari server."}), 500


@mws_bp.route("/create-mws", methods=["GET", "POST"])
@require_role("admin", "superadmin")
@limiter.limit("30 per minute")
def create_mws():
    if request.method == "POST":
        try:
            validate_csrf(request.headers.get("X-CSRFToken"))
        except ValidationError:
            return jsonify({"success": False, "error": "CSRF token tidak valid atau hilang."}), 400

        try:
            req_data = request.get_json()
            if not req_data:
                return jsonify({"success": False, "error": "Request body harus berupa JSON."}), 400

            if not req_data.get("tittle_name") or not req_data.get("jobType"):
                return jsonify({"success": False, "error": "Tittle dan Jenis Pekerjaan wajib diisi."}), 400

            part_id = create_mws_with_steps(req_data)
            return jsonify({"success": True, "partId": part_id}), 201
        except IntegrityError as exc:
            db.session.rollback()
            current_app.logger.error(f"IntegrityError saat create MWS: {exc}", exc_info=True)
            return jsonify({"success": False, "error": "Gagal membuat ID unik karena duplikasi. Silakan coba lagi."}), 500
        except Exception as exc:
            db.session.rollback()
            current_app.logger.error(f"Error tak terduga saat create MWS: {exc}", exc_info=True)
            return jsonify({"success": False, "error": "Terjadi kesalahan internal pada server."}), 500

    return render_template("maintenance_forms/create_mws.html")


@mws_bp.route("/delete-mws/<part_id>", methods=["DELETE"])
@require_role("admin", "superadmin")
@limiter.limit("35 per minute")
def delete_mws(part_id):
    try:
        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "MWS tidak ditemukan."}), 404
        db.session.delete(mws_part)
        db.session.commit()
        return jsonify({"success": True, "message": "MWS berhasil dihapus."})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error deleting MWS {part_id}: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@mws_bp.route("/mws/<part_id>")
@login_required
@limiter.limit("60 per minute")
def mws_detail(part_id):
    try:
        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            flash("MWS tidak ditemukan!", "error")
            return redirect(url_for("dashboard.dashboard"))

        if getattr(current_user, "role", None) == "mechanic":
            profile = current_user.area
            if not profile:
                flash("Profil penugasan Anda tidak ditemukan.", "error")
                return redirect(url_for("dashboard.mechanic_dashboard"))

            customer_ok = "*" in profile.assigned_customers or mws_part.customer in profile.assigned_customers
            area_ok = "*" in profile.assigned_shop_area or mws_part.shopArea in profile.assigned_shop_area
            if not (customer_ok and area_ok):
                flash(
                    "Anda tidak memiliki izin untuk mengakses MWS ini karena tidak sesuai dengan customer atau area Anda.",
                    "warning",
                )
                return redirect(url_for("dashboard.mechanic_dashboard"))

        users = get_users_from_db()
        mechanics = User.query.filter_by(role="mechanic").all()
        mechanics_data = {m.nik: m.to_dict() for m in mechanics}

        is_mechanic_busy = False
        if current_user.is_authenticated and getattr(current_user, "role", None) == "mechanic":
            is_mechanic_busy = is_mechanic_on_active_step(current_user.nik)

        return render_template(
            "maintenance_forms/mws_detail.html",
            part=mws_part.to_dict(),
            part_id=part_id,
            users=users,
            all_mechanics=mechanics_data,
            is_mechanic_busy=is_mechanic_busy,
        )
    except Exception as exc:
        current_app.logger.error(f"Error getting MWS detail {part_id}: {exc}", exc_info=True)
        flash("Terjadi kesalahan saat memuat data!", "error")
        return redirect(url_for("dashboard.dashboard"))


@mws_bp.route("/duplicate-mws/<original_part_id>", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("20 per minute")
def duplicate_mws(original_part_id):
    try:
        new_part_id, error_msg, status_code = duplicate_mws_with_steps(original_part_id)
        if error_msg:
            return jsonify({"success": False, "error": error_msg}), status_code

        redirect_url = url_for("mws.mws_detail", part_id=new_part_id)
        return jsonify({"success": True, "newPartId": new_part_id, "redirect_url": redirect_url}), 201
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error saat menduplikasi MWS: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan internal pada server saat duplikasi."}), 500


@mws_bp.route("/update_mws_information", methods=["POST"])
@login_required
@limiter.limit("40 per minute")
def update_mws_info():
    try:
        data = request.get_json()
        if not data:
            return jsonify({"success": False, "error": "Request JSON tidak valid."}), 400

        part_id = data.pop("partId", None)
        if not part_id:
            return jsonify({"success": False, "error": "Part ID tidak ditemukan dalam request."}), 400

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": f"Part dengan ID {part_id} tidak ditemukan."}), 404

        apply_mws_updates(mws_part, data)
        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error di /update_mws_information: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan internal pada server."}), 500


@mws_bp.route("/update_dates", methods=["POST"])
@require_role("mechanic")
@limiter.limit("50 per minute")
def update_dates():
    try:
        req_data = request.get_json() or {}
        part_id = req_data.get("partId")
        field = req_data.get("field")
        value = req_data.get("value")

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"error": "Part not found"}), 404

        old_start_date = mws_part.startDate
        if value:
            date_value = parse_date_string(value)
            if date_value is None:
                return jsonify({"error": "Invalid date format"}), 400
            setattr(mws_part, field, date_value)
        else:
            setattr(mws_part, field, None)

        if field == "startDate" and mws_part.startDate != old_start_date:
            mws_part.update_stripping_deadline()

        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error updating dates: {exc}", exc_info=True)
        return jsonify({"error": "Database error"}), 500


@mws_bp.route("/sign_document", methods=["POST"])
@login_required
@limiter.limit("20 per minute")
def sign_document():
    try:
        data = request.get_json() or {}
        # Support both {partId, type} (sign.js) and legacy swapped {type, partId} (base.js)
        if data.get("type") in VALID_SIGN_TYPES:
            part_id = data.get("partId")
            sign_type = data.get("type")
        else:
            part_id = data.get("type")
            sign_type = data.get("partId")

        if not part_id:
            return jsonify({"success": False, "error": "partId tidak ada dalam request"}), 400

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "Part not found"}), 404

        ok, error_msg, status_code = apply_signature(mws_part, sign_type, current_user.role)
        if not ok:
            return jsonify({"success": False, "error": error_msg}), status_code

        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error signing document: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@mws_bp.route("/cancel_signature", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("20 per minute")
def cancel_signature():
    try:
        req_data = request.get_json() or {}
        part_id = req_data.get("partId")
        sign_type = req_data.get("type")

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"error": "Part not found"}), 404

        if not clear_signature(mws_part, sign_type):
            return jsonify({"error": "Invalid signature type"}), 400

        db.session.commit()
        return jsonify({"success": True, "message": f"{sign_type.title()} signature berhasil dibatalkan"})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error cancelling signature: {exc}", exc_info=True)
        return jsonify({"error": "Database error"}), 500


@mws_bp.route("/set_urgent_status/<part_id>", methods=["POST"])
@login_required
@limiter.limit("10 per minute")
def set_urgent_status(part_id):
    try:
        req_data = request.get_json() or {}
        action = req_data.get("action")

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "Part tidak ditemukan"}), 404

        role = current_user.role
        if action == "request" and role == "mechanic":
            mws_part.urgent_request = True
            mws_part.urgent_request_by = current_user.nik
        elif action == "cancel_request" and role == "mechanic":
            mws_part.urgent_request = False
            mws_part.urgent_request_by = None
        elif action == "approve" and role in ("admin", "superadmin"):
            mws_part.is_urgent = True
            mws_part.urgent_request = False
        elif action == "reject_request" and role in ("admin", "superadmin"):
            mws_part.is_urgent = False
            mws_part.urgent_request = False
            mws_part.urgent_request_by = None
        elif action == "toggle" and role in ("admin", "superadmin"):
            mws_part.is_urgent = not mws_part.is_urgent
            mws_part.urgent_request = False
            if not mws_part.is_urgent:
                mws_part.urgent_request_by = None
        else:
            return jsonify({"success": False, "error": "Aksi tidak diizinkan untuk peran Anda."}), 403

        db.session.commit()
        return jsonify({"success": True, "message": "Status urgensi berhasil diperbarui."})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error setting urgent status: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@mws_bp.route("/get_stripping_status/<part_id>")
@login_required
@limiter.limit("30 per minute")
def get_stripping_status(part_id):
    """Get current stripping status for a specific part."""
    try:
        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "Part tidak ditemukan"}), 404
        return jsonify({"success": True, "status": mws_part.get_stripping_status()})
    except Exception as exc:
        current_app.logger.error(f"Error getting stripping status: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@mws_bp.route("/mws/print/<part_id>")
@require_role("admin", "superadmin")
def print_mws(part_id):
    try:
        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return "MWS tidak ditemukan", 404

        steps = MwsStep.query.filter_by(mws_part_id=mws_part.id).order_by(MwsStep.no).all()
        users = get_users_from_db()
        part_data = build_print_mws_data(mws_part, steps, users)
        return render_template("maintenance_forms/print_mws.html", part=part_data)
    except Exception as exc:
        current_app.logger.error(f"Error generating print MWS for part_id {part_id}: {exc}", exc_info=True)
        return "Terjadi kesalahan internal saat membuat halaman cetak.", 500
