# type: ignore
from flask import Blueprint, current_app, jsonify, request
from flask_login import login_required

from extensions import limiter
from models import MwsPart, Stripping, db
from services.stripping_service import (
    create_stripping_record,
    delete_stripping_record,
    update_stripping_record,
)
from utils.decorators import require_role

stripping_bp = Blueprint("stripping", __name__)


@stripping_bp.route("/get_stripping/<part_id>")
@login_required
@limiter.limit("60 per minute")
def get_stripping_data(part_id):
    try:
        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "MWS Part tidak ditemukan."}), 404
        strep_data = [record.to_dict() for record in mws_part.stripping]
        return jsonify({"success": True, "data": strep_data})
    except Exception as exc:
        current_app.logger.error(
            f"Error saat mengambil data Strep untuk part_id {part_id}: {exc}", exc_info=True
        )
        return jsonify({"success": False, "error": "Terjadi kesalahan internal pada server."}), 500


@stripping_bp.route("/add_stripping/<part_id>", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("30 per minute")
def add_stripping(part_id):
    try:
        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "MWS Part tidak ditemukan."}), 404

        data = request.get_json() or {}
        new_strep = create_stripping_record(mws_part, data)
        return (
            jsonify(
                {
                    "success": True,
                    "message": "Data stripping berhasil ditambahkan.",
                    "data": new_strep.to_dict(),
                }
            ),
            201,
        )
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error saat menambahkan data stripping: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan pada server."}), 500


@stripping_bp.route("/edit_stripping/<int:strep_id>", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("30 per minute")
def edit_stripping(strep_id):
    try:
        strep_record = Stripping.query.get(strep_id)
        if not strep_record:
            return jsonify({"success": False, "error": "Data stripping tidak ditemukan."}), 404

        data = request.get_json()
        if not data:
            return jsonify({"success": False, "error": "Request data tidak valid."}), 400

        update_stripping_record(strep_record, data)
        return jsonify(
            {
                "success": True,
                "message": "Data stripping berhasil diperbarui.",
                "data": strep_record.to_dict(),
            }
        )
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error saat mengedit data stripping: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan pada server."}), 500


@stripping_bp.route("/delete_stripping/<int:strep_id>", methods=["DELETE"])
@require_role("admin", "superadmin")
@limiter.limit("30 per minute")
def delete_stripping(strep_id):
    try:
        strep_record = Stripping.query.get(strep_id)
        if not strep_record:
            return jsonify({"success": False, "error": "Data stripping tidak ditemukan."}), 404

        delete_stripping_record(strep_record)
        return jsonify({"success": True, "message": "Data stripping berhasil dihapus."})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error saat menghapus data stripping: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan pada server."}), 500
