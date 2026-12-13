# type: ignore
import json
from flask import Blueprint, current_app, jsonify, request

from extensions import limiter
from models import MwsPart, MwsStep, db
from services.attachment_service import delete_cloudinary_asset, upload_files_to_cloudinary
from utils.decorators import require_role

attachments_bp = Blueprint("attachments", __name__)


@attachments_bp.route("/upload_attachment/<part_id>", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("15 per minute")
def upload_attachment(part_id):
    mws_part = MwsPart.query.filter_by(part_id=part_id).first_or_404()

    uploaded_files = request.files.getlist("attachment")
    if not uploaded_files or all(f.filename == "" for f in uploaded_files):
        return jsonify({"success": False, "error": "Tidak ada file yang dipilih."}), 400

    try:
        current_attachments = json.loads(mws_part.attachment) if mws_part.attachment else []
    except json.JSONDecodeError:
        current_attachments = []

    try:
        uploaded_items = upload_files_to_cloudinary(uploaded_files, f"mws/{part_id}")
        if not uploaded_items:
            return jsonify({"success": False, "error": "Tipe file tidak diizinkan."}), 400

        current_attachments.extend(uploaded_items)
        mws_part.attachment = json.dumps(current_attachments)
        db.session.commit()

        return jsonify(
            {
                "success": True,
                "message": f"{len(uploaded_items)} file berhasil diunggah.",
                "attachments": current_attachments,
            }
        )
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(
            f"Error saat mengunggah lampiran untuk part_id {part_id}: {exc}", exc_info=True
        )
        return jsonify({"success": False, "error": "Terjadi kesalahan internal pada server."}), 500


@attachments_bp.route("/delete_attachment/<part_id>/<path:public_id>", methods=["DELETE"])
@require_role("admin", "superadmin")
@limiter.limit("30 per minute")
def delete_attachment(part_id, public_id):
    mws_part = MwsPart.query.filter_by(part_id=part_id).first_or_404()
    if not mws_part.attachment:
        return jsonify({"success": False, "error": "Lampiran tidak ditemukan."}), 404

    try:
        attachments = json.loads(mws_part.attachment)
        attachment_to_delete = next(
            (att for att in attachments if att.get("public_id") == public_id), None
        )
        if not attachment_to_delete:
            return jsonify({"success": False, "error": "Lampiran tidak ditemukan dalam catatan."}), 404

        delete_cloudinary_asset(public_id)
        attachments.remove(attachment_to_delete)
        mws_part.attachment = json.dumps(attachments)
        db.session.commit()
        return jsonify({"success": True, "message": "Lampiran berhasil dihapus."})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error saat menghapus lampiran {public_id}: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan internal."}), 500


@attachments_bp.route("/upload_step_attachment/<part_id>/<int:step_no>", methods=["POST"])
@require_role("admin", "superadmin", "mechanic")
@limiter.limit("15 per minute")
def upload_step_attachment(part_id, step_no):
    """Menangani unggahan file untuk langkah MWS tertentu."""
    mws_part = MwsPart.query.filter_by(part_id=part_id).first_or_404()
    step = MwsStep.query.filter_by(mws_part_id=mws_part.id, no=step_no).first_or_404()

    uploaded_files = request.files.getlist("attachments")
    if not uploaded_files or all(f.filename == "" for f in uploaded_files):
        return jsonify({"success": False, "error": "Tidak ada file yang dipilih untuk diunggah."}), 400

    try:
        uploaded_items = upload_files_to_cloudinary(
            uploaded_files, f"mws/{part_id}/step_{step_no}"
        )
        if not uploaded_items:
            return jsonify({"success": False, "error": "Jenis file yang dipilih tidak diizinkan."}), 400

        for item in uploaded_items:
            step.add_attachment(item)

        db.session.commit()
        return jsonify(
            {
                "success": True,
                "message": f"{len(uploaded_items)} file berhasil diunggah ke langkah {step_no}.",
                "attachments": step.get_attachments(),
            }
        )
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(
            f"Error saat mengunggah lampiran langkah untuk part_id {part_id}, step {step_no}: {exc}",
            exc_info=True,
        )
        return jsonify({"success": False, "error": "Terjadi kesalahan server internal saat mengunggah file."}), 500


@attachments_bp.route("/delete_step_attachment/<part_id>/<int:step_no>/<path:public_id>", methods=["DELETE"])
@require_role("admin", "superadmin", "mechanic")
@limiter.limit("30 per minute")
def delete_step_attachment(part_id, step_no, public_id):
    """Menangani penghapusan lampiran tertentu dari langkah MWS."""
    mws_part = MwsPart.query.filter_by(part_id=part_id).first_or_404()
    step = MwsStep.query.filter_by(mws_part_id=mws_part.id, no=step_no).first_or_404()

    try:
        if not step.remove_attachment(public_id):
            return jsonify({"success": False, "error": "Lampiran tidak ditemukan dalam catatan."}), 404

        delete_cloudinary_asset(public_id)
        db.session.commit()
        return jsonify({"success": True, "message": "Lampiran berhasil dihapus."})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error saat menghapus lampiran langkah {public_id}: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan internal saat menghapus lampiran."}), 500
