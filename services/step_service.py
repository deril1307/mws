# type: ignore
import json
from datetime import datetime, timezone
import cloudinary.uploader
from flask import current_app

from models import MwsStep, db
from utils.helpers import is_mechanic_on_active_step, update_mws_status


def insert_step_after(mws_part, after_step_no, description):
    """Insert a new step after after_step_no and shift subsequent step numbers."""
    steps_to_update = MwsStep.query.filter(
        MwsStep.mws_part_id == mws_part.id,
        MwsStep.no > after_step_no,
    ).all()
    for step in steps_to_update:
        step.no += 1

    new_step = MwsStep(
        mws_part_id=mws_part.id,
        no=after_step_no + 1,
        description=description,
        status="pending",
    )
    new_step.set_details([])
    db.session.add(new_step)
    update_mws_status(mws_part)


def delete_step_and_renumber(mws_part, step):
    """Delete a step and decrement numbering on subsequent steps."""
    deleted_no = step.no
    db.session.delete(step)
    remaining_steps = (
        MwsStep.query.filter(
            MwsStep.mws_part_id == mws_part.id,
            MwsStep.no > deleted_no,
        )
        .order_by(MwsStep.no)
        .all()
    )
    for remaining in remaining_steps:
        remaining.no -= 1
    update_mws_status(mws_part)


def delete_multiple_steps_and_renumber(mws_part, steps_to_delete_nos):
    """Delete selected steps by step number and renumber remaining steps sequentially."""
    MwsStep.query.filter(
        MwsStep.mws_part_id == mws_part.id,
        MwsStep.no.in_(steps_to_delete_nos),
    ).delete(synchronize_session=False)

    remaining_steps = (
        MwsStep.query.filter(MwsStep.mws_part_id == mws_part.id)
        .order_by(MwsStep.no)
        .all()
    )
    for index, step in enumerate(remaining_steps):
        step.no = index + 1

    update_mws_status(mws_part)


def delete_all_steps_and_attachments(mws_part):
    """Delete all steps of an MWS along with their Cloudinary attachments."""
    steps_to_delete = MwsStep.query.filter_by(mws_part_id=mws_part.id).all()
    if not steps_to_delete:
        return False

    for step in steps_to_delete:
        if step.attachments:
            try:
                attachments = json.loads(step.attachments)
                for attachment in attachments:
                    public_id = attachment.get("public_id")
                    if public_id:
                        cloudinary.uploader.destroy(public_id)
            except (json.JSONDecodeError, Exception) as exc:
                current_app.logger.error(
                    f"Gagal menghapus lampiran Cloudinary untuk step {step.no} di MWS {mws_part.part_id}: {exc}"
                )
        db.session.delete(step)

    update_mws_status(mws_part)
    mws_part.total_duration = "00:00"
    mws_part.men_powers = 0
    return True


def update_step_status_with_rules(mws_part, step, new_status, user):
    """Update step status, handle Final Inspection reset on unapproval, and sync MWS status."""
    old_status = step.status
    step.status = new_status

    if new_status == "completed":
        step.completedBy = user.nik
        step.completedDate = datetime.now().strftime("%Y-%m-%d")
        if user.role == "quality1":
            mws_part.update_schedule_performance()
            mws_part.update_shipping_performance()
    elif new_status == "in_progress":
        if mws_part.status == "pending":
            mws_part.status = "in_progress"
        if step.no > mws_part.currentStep:
            mws_part.currentStep = step.no
    elif new_status == "pending":
        step.tech = ""
        step.insp = ""
        step.completedBy = ""
        step.completedDate = None

    if old_status == "completed" and new_status != "completed":
        final_inspection_step = MwsStep.query.filter(
            MwsStep.mws_part_id == mws_part.id,
            MwsStep.description.ilike("Final Inspection"),
        ).first()

        if final_inspection_step and final_inspection_step.status == "completed":
            final_inspection_step.status = "in_progress"
            final_inspection_step.tech = ""
            final_inspection_step.insp = ""
            final_inspection_step.completedBy = ""
            final_inspection_step.completedDate = None
            mws_part.status_s_us = None
            current_app.logger.info(
                f"Final Inspection step for MWS {mws_part.part_id} has been reset due to unapproval of step {step.no}."
            )

    update_mws_status(mws_part)


def start_step_timer(mws_part, step):
    """Start step timer and initialize MWS startDate if missing."""
    if not mws_part.startDate:
        mws_part.startDate = datetime.now().date()
        if hasattr(mws_part, "update_stripping_deadline"):
            mws_part.update_stripping_deadline()

    step.timer_start_time = datetime.now(timezone.utc).isoformat()


def stop_step_timer(mws_part, step):
    """Stop step timer, accumulate duration into HH:MM, and refresh MWS total duration."""
    start_time = datetime.fromisoformat(step.timer_start_time)
    stop_time = datetime.now(timezone.utc)
    duration_in_minutes = int((stop_time - start_time).total_seconds() / 60)

    existing = step.hours or "00:00"
    if ":" in existing:
        try:
            existing_hours, existing_minutes = map(int, existing.split(":"))
            existing_total_minutes = existing_hours * 60 + existing_minutes
        except ValueError:
            existing_total_minutes = 0
    else:
        try:
            existing_total_minutes = int(float(existing) * 60)
        except ValueError:
            existing_total_minutes = 0

    total_minutes = existing_total_minutes + duration_in_minutes
    formatted_time = f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"

    step.hours = formatted_time
    step.timer_start_time = None
    mws_part.update_total_duration()
    return formatted_time


def _norm(value):
    return value.strip().lower() if isinstance(value, str) else ""


def _to_list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return [x for x in value if isinstance(x, (str, int, float))]
    if isinstance(value, (str, int, float)):
        return [value]
    return []


def add_mechanic_to_step_logic(mws_part, step, user):
    """Validate mechanic assignment & busy state, then sign mechanic onto step."""
    profile = user.area
    if not profile:
        return False, "Profil penugasan Anda tidak ditemukan.", 403

    assigned_customers = [_norm(x) for x in _to_list(profile.assigned_customers)]
    assigned_areas = [_norm(x) for x in _to_list(profile.assigned_shop_area)]
    customer_ok = assigned_customers and (
        "*" in assigned_customers or _norm(mws_part.customer) in assigned_customers
    )
    area_ok = assigned_areas and (
        "*" in assigned_areas or _norm(mws_part.shopArea) in assigned_areas
    )
    if not (customer_ok and area_ok):
        return (
            False,
            "Anda tidak memiliki akses untuk mengerjakan MWS dari customer atau area ini.",
            403,
        )

    if is_mechanic_on_active_step(user.nik):
        return (
            False,
            "Anda masih terikat pada pekerjaan yang belum selesai (belum di-approve oleh Quality). Selesaikan pekerjaan sebelumnya hingga tuntas.",
            409,
        )

    step.add_mechanic(user.nik)
    if step.status == "pending":
        step.status = "in_progress"
        update_mws_status(mws_part)
    mws_part.update_men_powers()
    return True, "Anda berhasil Sign On ke langkah ini.", 200


def remove_mechanic_from_step_logic(mws_part, step, nik_to_remove):
    """Remove mechanic NIK from step and revert step status if empty."""
    mechanics_list = step.get_mechanics()
    if nik_to_remove not in mechanics_list:
        return False, "Mekanik tidak ditemukan pada langkah kerja ini.", 404

    mechanics_list.remove(nik_to_remove)
    step.man = json.dumps(mechanics_list)
    mws_part.update_men_powers()

    if not mechanics_list and step.status == "in_progress":
        step.status = "pending"
        update_mws_status(mws_part)

    return True, f"Mekanik {nik_to_remove} berhasil dihapus.", 200
