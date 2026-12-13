# type: ignore
from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_
from sqlalchemy.orm import joinedload, selectinload

from extensions import limiter
from models import MwsPart, db
from services.mws_service import apply_mws_updates
from utils.decorators import require_role
from utils.helpers import get_users_from_db, render_error_page

strep_control_bp = Blueprint("strep_control", __name__)


@strep_control_bp.route("/strep")
@login_required
@limiter.limit("60 per minute")
def all_strep_page():
    try:
        return render_template("components/all_strep.html", user=current_user, parts={})
    except Exception as exc:
        current_app.logger.error(f"Error rendering All Strep page: {exc}", exc_info=True)
        return render_error_page(exc)


@strep_control_bp.route("/get-strep")
@login_required
@limiter.limit("60 per minute")
def get_all_strep():
    """Mengambil data MwsPart menggunakan paginasi, mendukung pencarian, dan pengurutan."""
    try:
        page = request.args.get("page", 1, type=int)
        per_page = request.args.get("per_page", 50, type=int)
        search_query = request.args.get("q", "", type=str).strip()
        sort_order = request.args.get("sort_order", "desc", type=str)

        base_query = MwsPart.query.options(joinedload(MwsPart.steps))
        if search_query:
            search_term = f"%{search_query}%"
            base_query = base_query.filter(
                or_(
                    MwsPart.iwoNo.ilike(search_term),
                    MwsPart.partNumber.ilike(search_term),
                    MwsPart.serialNumber.ilike(search_term),
                    MwsPart.tittle.ilike(search_term),
                    MwsPart.customer.ilike(search_term),
                    MwsPart.wbsNo.ilike(search_term),
                    MwsPart.shopArea.ilike(search_term),
                )
            )

        ordered_query = (
            base_query.order_by(MwsPart.id.asc())
            if sort_order == "asc"
            else base_query.order_by(MwsPart.id.desc())
        )
        pagination = ordered_query.paginate(page=page, per_page=per_page, error_out=False)

        data = []
        for part in pagination.items:
            part_dict = part.to_dict()
            part_dict["steps"] = [{"man": step.man} for step in part.steps]
            data.append(part_dict)

        return jsonify(
            {
                "success": True,
                "data": {"parts": data, "users": get_users_from_db()},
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
        current_app.logger.error(f"Error fetching all Strep data with pagination: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "An internal server error occurred."}), 500


@strep_control_bp.route("/update-strep/<part_id>", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("30 per minute")
def update_all_strep(part_id):
    try:
        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": f"MWS Part dengan ID {part_id} tidak ditemukan."}), 404

        data = request.get_json()
        if not data:
            return jsonify({"success": False, "error": "Request JSON tidak valid."}), 400

        apply_mws_updates(
            mws_part, data, empty_to_none=True, update_stripping_diff=True
        )
        db.session.commit()
        return jsonify({"success": True, "message": f"Data untuk {part_id} berhasil diperbarui."})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error di /update-strep/{part_id}: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan internal pada server."}), 500


@strep_control_bp.route("/control")
@login_required
@limiter.limit("60 per minute")
def control_page():
    try:
        page = request.args.get("page", 1, type=int)
        search_query = request.args.get("q", "", type=str).strip()
        per_page = 10

        base_query = MwsPart.query.options(selectinload(MwsPart.stripping))
        if search_query:
            search_term = f"%{search_query}%"
            base_query = base_query.filter(
                or_(
                    MwsPart.iwoNo.ilike(search_term),
                    MwsPart.tittle.ilike(search_term),
                    MwsPart.serialNumber.ilike(search_term),
                    MwsPart.customer.ilike(search_term),
                )
            )

        ordered_query = base_query.order_by(MwsPart.iwoDate.desc(), MwsPart.id.desc())
        pagination = ordered_query.paginate(page=page, per_page=per_page, error_out=False)

        return render_template(
            "components/control.html",
            control_data=pagination.items,
            pagination=pagination,
            search_query=search_query,
            parts={},
        )
    except Exception as exc:
        current_app.logger.error(f"Error rendering control page with pagination: {exc}", exc_info=True)
        return render_error_page(exc)


@strep_control_bp.route("/control/detail/<iwo_no>")
@login_required
def detail_control(iwo_no):
    mws_part = MwsPart.query.filter_by(iwoNo=iwo_no).first()
    if mws_part:
        return redirect(url_for("mws.mws_detail", part_id=mws_part.part_id))
    flash(f'Data dengan IWO No "{iwo_no}" tidak ditemukan.', "warning")
    return redirect(url_for("strep_control.control_page"))


@strep_control_bp.route("/internal-work-order")
@login_required
@require_role("admin", "superadmin")
@limiter.limit("60 per minute")
def internal_work_order():
    try:
        search_query = request.args.get("search_iwo", "").strip()
        part = None
        if search_query:
            part = MwsPart.query.filter_by(iwoNo=search_query).first()
            if not part:
                flash(f'IWO dengan nomor "{search_query}" tidak ditemukan.', "warning")

        return render_template(
            "maintenance_forms/internal_work_order.html",
            part=part,
            search_query=search_query,
        )
    except Exception as exc:
        current_app.logger.error(f"Error di route /internal-work-order: {exc}", exc_info=True)
        return render_error_page(500)
