# type: ignore
from flask import Blueprint, current_app, jsonify, request
from flask_login import current_user, login_required

from extensions import csrf, limiter
from models import MwsPart, MwsStep, db
from services.step_service import (
    add_mechanic_to_step_logic,
    delete_all_steps_and_attachments,
    delete_multiple_steps_and_renumber,
    delete_step_and_renumber,
    insert_step_after,
    remove_mechanic_from_step_logic,
    start_step_timer,
    stop_step_timer,
    update_step_status_with_rules,
)
from utils.decorators import require_role
from utils.helpers import check_mws_readiness

steps_bp = Blueprint("steps", __name__)


def _get_part_and_step(part_id, step_no):
    """Fetch MwsPart and matching MwsStep or return error response tuple."""
    mws_part = MwsPart.query.filter_by(part_id=part_id).first()
    if not mws_part:
        return None, None, (jsonify({"success": False, "error": "Part tidak ditemukan"}), 404)
    step = MwsStep.query.filter_by(mws_part_id=mws_part.id, no=step_no).first()
    if not step:
        return mws_part, None, (jsonify({"success": False, "error": "Langkah kerja tidak ditemukan"}), 404)
    return mws_part, step, None


@steps_bp.route("/insert_step/<part_id>", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("30 per minute")
def insert_step(part_id):
    try:
        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "Part tidak ditemukan"}), 404

        req_data = request.get_json() or {}
        new_description = req_data.get("description")
        after_step_no = req_data.get("after_step_no")
        if not new_description or after_step_no is None:
            return jsonify({"success": False, "error": "Data tidak lengkap"}), 400

        insert_step_after(mws_part, after_step_no, new_description)
        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error inserting step: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@steps_bp.route("/update_step_description/<part_id>/<int:step_no>", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("30 per minute")
def update_step_description(part_id, step_no):
    try:
        _, step, error_resp = _get_part_and_step(part_id, step_no)
        if error_resp:
            return error_resp

        new_description = (request.get_json() or {}).get("description")
        if not new_description:
            return jsonify({"success": False, "error": "Deskripsi tidak boleh kosong"}), 400

        step.description = new_description
        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error updating step description: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@steps_bp.route("/delete_step/<part_id>/<int:step_no>", methods=["DELETE"])
@require_role("admin", "superadmin")
@limiter.limit("20 per minute")
def delete_step(part_id, step_no):
    try:
        mws_part, step_to_delete, error_resp = _get_part_and_step(part_id, step_no)
        if error_resp:
            return error_resp

        delete_step_and_renumber(mws_part, step_to_delete)
        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error deleting step: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@steps_bp.route("/delete_multiple_steps/<part_id>", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("10 per minute")
def delete_multiple_steps(part_id):
    try:
        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "MWS Part tidak ditemukan."}), 404

        data = request.get_json() or {}
        steps_to_delete_nos = data.get("steps")
        if not isinstance(steps_to_delete_nos, list) or not steps_to_delete_nos:
            return jsonify({"success": False, "error": "Data step untuk dihapus tidak valid."}), 400

        delete_multiple_steps_and_renumber(mws_part, steps_to_delete_nos)
        db.session.commit()
        return jsonify({"success": True, "message": f"{len(steps_to_delete_nos)} langkah kerja berhasil dihapus."})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(
            f"Error saat menghapus beberapa step untuk MWS {part_id}: {exc}", exc_info=True
        )
        return jsonify({"success": False, "error": "Terjadi kesalahan internal pada server."}), 500


@steps_bp.route("/delete_all_steps/<part_id>", methods=["DELETE"])
@require_role("admin", "superadmin")
@limiter.limit("10 per minute")
def delete_all_steps(part_id):
    try:
        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "MWS Part tidak ditemukan."}), 404

        if not delete_all_steps_and_attachments(mws_part):
            return jsonify({"success": False, "error": "Tidak ada langkah kerja untuk dihapus."}), 400

        db.session.commit()
        return jsonify({"success": True, "message": "Semua langkah kerja berhasil dihapus."})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(
            f"Error saat menghapus semua step untuk MWS {part_id}: {exc}", exc_info=True
        )
        return jsonify({"success": False, "error": "Terjadi kesalahan internal pada server."}), 500


@steps_bp.route("/update_step_field", methods=["POST"])
@login_required
@limiter.limit("50 per minute")
def update_step_field():
    try:
        req_data = request.get_json() or {}
        part_id = req_data.get("partId")
        step_no = req_data.get("stepNo")
        field = req_data.get("field")
        value = req_data.get("value")

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "Part not found"}), 404

        is_ready, error_response, status_code = check_mws_readiness(mws_part)
        if not is_ready and field not in ("planMan", "planHours"):
            return error_response, status_code

        step = MwsStep.query.filter_by(mws_part_id=mws_part.id, no=step_no).first()
        if not step:
            return jsonify({"success": False, "error": "Step not found"}), 404

        if field in ("planMan", "planHours") and current_user.role not in ("admin", "superadmin"):
            return jsonify({"success": False, "error": "Hanya Admin atau Superadmin yang dapat mengubah data perencanaan."}), 403
        if field in ("man", "hours") and current_user.role != "mechanic":
            return jsonify({"success": False, "error": "Hanya mekanik yang dapat mengubah MAN dan Hours"}), 403
        if field == "insp" and current_user.role != "quality1":
            return jsonify({"success": False, "error": "Hanya Quality Inspector yang dapat mengubah INSP"}), 403

        setattr(step, field, value)
        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error updating step field: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@steps_bp.route("/update_step_status", methods=["POST"])
@login_required
@limiter.limit("40 per minute")
def update_step_status():
    try:
        req_data = request.get_json() or {}
        part_id = req_data.get("partId")
        step_no = req_data.get("stepNo")
        new_status = req_data.get("status")

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "Part tidak ditemukan"}), 404

        is_ready, error_response, status_code = check_mws_readiness(mws_part)
        if not is_ready:
            return error_response, status_code

        step = MwsStep.query.filter_by(mws_part_id=mws_part.id, no=step_no).first()
        if not step:
            return jsonify({"success": False, "error": "Langkah kerja tidak ditemukan"}), 404

        if current_user.role == "mechanic" and new_status == "in_progress":
            if not step.man or not step.hours:
                return jsonify(
                    {
                        "success": False,
                        "error": "Server validation: Harap isi MAN dan Hours sebelum melakukan approval.",
                    }
                ), 400

        update_step_status_with_rules(mws_part, step, new_status, current_user)
        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error updating step status: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@steps_bp.route("/update_step_details", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("30 per minute")
def update_step_details():
    try:
        req_data = request.get_json() or {}
        part_id = req_data.get("partId")
        step_no = req_data.get("stepNo")
        new_details = req_data.get("details")

        if not all([part_id, step_no is not None, isinstance(new_details, list)]):
            return jsonify({"success": False, "error": "Data tidak lengkap atau format salah"}), 400

        _, step, error_resp = _get_part_and_step(part_id, step_no)
        if error_resp:
            return error_resp

        step.set_details(new_details)
        db.session.commit()
        return jsonify({"success": True, "message": "Catatan berhasil diperbarui."})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error updating step details: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@steps_bp.route("/update_step_after_submission", methods=["POST"])
@csrf.exempt
@require_role("mechanic")
@limiter.limit("40 per minute")
def update_step_after_submission():
    try:
        req_data = request.get_json() or {}
        part_id = req_data.get("partId")
        step_no = req_data.get("stepNo")
        man_val = req_data.get("man")
        hours_val = req_data.get("hours")
        tech_val = req_data.get("tech")

        if not all([part_id, step_no, man_val, hours_val, tech_val]):
            return jsonify({"success": False, "error": "Data tidak lengkap"}), 400

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "Part tidak ditemukan"}), 404

        is_ready, error_response, status_code = check_mws_readiness(mws_part)
        if not is_ready:
            return error_response, status_code

        step = MwsStep.query.filter_by(mws_part_id=mws_part.id, no=step_no).first()
        if not step:
            return jsonify({"success": False, "error": "Langkah kerja tidak ditemukan"}), 404

        if step.status != "in_progress":
            return jsonify(
                {
                    "success": False,
                    "error": 'Aksi ini hanya diizinkan untuk langkah kerja yang berstatus "in progress"',
                }
            ), 400

        try:
            step.man = man_val
            step.hours = f"{float(hours_val):.2f}"
            step.tech = tech_val
        except (ValueError, TypeError):
            return jsonify({"success": False, "error": "Nilai hours tidak valid"}), 400

        db.session.commit()
        return jsonify(
            {
                "success": True,
                "data": {"man": step.man, "hours": step.hours, "tech": step.tech},
            }
        )
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error updating step after submission: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@steps_bp.route("/start_timer", methods=["POST"])
@require_role("mechanic")
@limiter.limit("60 per minute")
def start_timer():
    try:
        req_data = request.get_json() or {}
        part_id = req_data.get("partId")
        step_no = req_data.get("stepNo")

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "Part tidak ditemukan"}), 404

        is_ready, error_response, status_code = check_mws_readiness(mws_part)
        if not is_ready:
            return error_response, status_code

        step = MwsStep.query.filter_by(mws_part_id=mws_part.id, no=step_no).first()
        if not step:
            return jsonify({"success": False, "error": "Langkah kerja tidak ditemukan"}), 404

        if step.timer_start_time:
            return jsonify({"success": False, "error": "Timer sudah berjalan untuk langkah ini"}), 400

        start_step_timer(mws_part, step)
        db.session.commit()
        return jsonify({"success": True})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error starting timer: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@steps_bp.route("/stop_timer", methods=["POST"])
@require_role("mechanic")
@limiter.limit("60 per minute")
def stop_timer():
    try:
        req_data = request.get_json() or {}
        part_id = req_data.get("partId")
        step_no = req_data.get("stepNo")

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "Part tidak ditemukan"}), 404

        is_ready, error_response, status_code = check_mws_readiness(mws_part)
        if not is_ready:
            return error_response, status_code

        step = MwsStep.query.filter_by(mws_part_id=mws_part.id, no=step_no).first()
        if not step:
            return jsonify({"success": False, "error": "Langkah kerja tidak ditemukan"}), 404

        if not step.timer_start_time:
            return jsonify({"success": False, "error": "Timer belum dimulai untuk langkah ini"}), 400

        formatted_time = stop_step_timer(mws_part, step)
        db.session.commit()
        return jsonify({"success": True, "hours": formatted_time})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error stopping timer: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Database error"}), 500


@steps_bp.route("/step/add_mechanic", methods=["POST"])
@require_role("mechanic")
@limiter.limit("50 per minute")
def add_mechanic_to_step():
    try:
        data = request.get_json() or {}
        part_id = data.get("partId")
        step_no = data.get("stepNo")

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "MWS tidak ditemukan."}), 404

        step = MwsStep.query.filter_by(mws_part_id=mws_part.id, no=step_no).first()
        if not step:
            return jsonify({"success": False, "error": "Langkah kerja tidak ditemukan."}), 404

        ok, message, status_code = add_mechanic_to_step_logic(mws_part, step, current_user)
        if not ok:
            return jsonify({"success": False, "error": message}), status_code

        db.session.commit()
        return jsonify({"success": True, "message": message})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error adding mechanic to step: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan pada server."}), 500


@steps_bp.route("/step/remove_mechanic", methods=["POST"])
@require_role("admin", "superadmin")
@limiter.limit("50 per minute")
def remove_mechanic_from_step():
    try:
        data = request.get_json() or {}
        part_id = data.get("partId")
        step_no = data.get("stepNo")
        nik_to_remove = data.get("nik")

        if not all([part_id, step_no, nik_to_remove]):
            return jsonify({"success": False, "error": "Data tidak lengkap (membutuhkan partId, stepNo, nik)."}), 400

        mws_part = MwsPart.query.filter_by(part_id=part_id).first()
        if not mws_part:
            return jsonify({"success": False, "error": "MWS tidak ditemukan."}), 404

        step = MwsStep.query.filter_by(mws_part_id=mws_part.id, no=step_no).first()
        if not step:
            return jsonify({"success": False, "error": "Langkah kerja tidak ditemukan."}), 404

        ok, message, status_code = remove_mechanic_from_step_logic(mws_part, step, nik_to_remove)
        if not ok:
            return jsonify({"success": False, "error": message}), status_code

        db.session.commit()
        return jsonify({"success": True, "message": message})
    except Exception as exc:
        db.session.rollback()
        current_app.logger.error(f"Error saat menghapus mekanik dari step: {exc}", exc_info=True)
        return jsonify({"success": False, "error": "Terjadi kesalahan internal pada server."}), 500
