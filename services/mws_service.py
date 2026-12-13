# type: ignore
import json
import re
import time
from datetime import datetime
import pytz
from flask import current_app
from sqlalchemy import Date, DateTime, desc, or_
from sqlalchemy.exc import IntegrityError

from config.constants import JOB_STEPS_TEMPLATES
from models import Customer, MwsPart, MwsStep, db
from utils.helpers import generate_iwo_number, parse_date_string, update_mws_status


def generate_next_part_id(use_for_update=False):
    """Generate sequential part_id in format MWS-XXX."""
    query = db.session.query(MwsPart).order_by(MwsPart.part_id.desc())
    if use_for_update:
        query = query.with_for_update()
    last_mws = query.first()

    next_num = 1
    if last_mws and last_mws.part_id:
        numeric_part = re.search(r"(\d+)$", last_mws.part_id)
        if numeric_part:
            next_num = int(numeric_part.group(1)) + 1

    return f"MWS-{next_num:03d}"


def _resolve_steps_template(job_type):
    """Find step template matching job_type, falling back to prefix or Repair."""
    template = JOB_STEPS_TEMPLATES.get(job_type)
    if template:
        return template

    for key, candidate in JOB_STEPS_TEMPLATES.items():
        if job_type.strip().startswith(key):
            return candidate

    current_app.logger.warning(
        f"Template untuk job type '{job_type}' tidak ditemukan, menggunakan default."
    )
    return JOB_STEPS_TEMPLATES["Repair"]


def create_mws_with_steps(req_data):
    """Create a new MwsPart and its default MwsStep rows."""
    tittle_name = req_data.get("tittle_name")
    job_type = req_data.get("jobType")
    part_id = generate_next_part_id(use_for_update=True)

    customer_name = req_data.get("customer", "")
    customer_obj = Customer.query.filter_by(company_name=customer_name).first()
    customer_id_to_set = customer_obj.id if customer_obj else None

    new_iwo_no = generate_iwo_number()
    jakarta_tz = pytz.timezone("Asia/Jakarta")
    current_jakarta_date = datetime.now(jakarta_tz).date()

    shop_area_value = req_data.get("shopArea", "")
    initial_status = "Form Out" if shop_area_value == "FO" else "pending"

    new_mws = MwsPart(
        part_id=part_id,
        partNumber=req_data.get("partNumber", ""),
        serialNumber=req_data.get("serialNumber", ""),
        tittle=tittle_name,
        jobType=job_type,
        ref=req_data.get("ref", ""),
        customer=customer_name,
        customer_id=customer_id_to_set,
        acType=req_data.get("acType", ""),
        wbsNo=req_data.get("wbsNo", ""),
        worksheetNo=req_data.get("worksheetNo", ""),
        iwoNo=new_iwo_no,
        iwoDate=current_jakarta_date,
        revision=req_data.get("revision", "1"),
        currentStep=1,
        ref_logistic_ppc=req_data.get("ref_logistic_ppc", ""),
        mdr_doc_defect=req_data.get("mdr_doc_defect", ""),
        capability=req_data.get("capability", ""),
        remark_mws=req_data.get("remark_mws", ""),
        test_result=req_data.get("test_result", ""),
        shopArea=shop_area_value,
        status=initial_status,
    )

    db.session.add(new_mws)
    db.session.flush()

    for step_data in _resolve_steps_template(job_type):
        step = MwsStep(
            mws_part_id=new_mws.id,
            no=step_data.get("no"),
            description=step_data.get("description"),
            status="pending",
            man="[]",
            hours="",
            tech="",
            insp="",
            planMan="",
            planHours="",
        )
        step.set_details(step_data.get("details", []))
        db.session.add(step)

    db.session.commit()
    return part_id


def duplicate_mws_with_steps(original_part_id, max_attempts=3):
    """Duplicate an existing MWS and its steps, retrying on ID race conditions."""
    for attempt in range(max_attempts):
        try:
            original_mws = MwsPart.query.filter_by(part_id=original_part_id).first()
            if not original_mws:
                return None, "MWS asli untuk duplikasi tidak ditemukan.", 404

            original_steps = (
                MwsStep.query.filter_by(mws_part_id=original_mws.id)
                .order_by(MwsStep.no)
                .all()
            )

            new_part_id = generate_next_part_id(use_for_update=True)
            new_iwo_no = generate_iwo_number()
            jakarta_tz = pytz.timezone("Asia/Jakarta")
            current_jakarta_date = datetime.now(jakarta_tz).date()

            new_mws = MwsPart(
                part_id=new_part_id,
                serialNumber=original_mws.serialNumber,
                status="pending",
                currentStep=1,
                iwoNo=new_iwo_no,
                iwoDate=current_jakarta_date,
                partNumber=original_mws.partNumber,
                tittle=original_mws.tittle,
                jobType=original_mws.jobType,
                ref=original_mws.ref,
                customer=original_mws.customer,
                customer_id=original_mws.customer_id,
                acType=original_mws.acType,
                wbsNo=original_mws.wbsNo,
                worksheetNo=original_mws.worksheetNo,
                shopArea=original_mws.shopArea,
                revision=original_mws.revision,
            )

            db.session.add(new_mws)
            db.session.flush()

            for original_step in original_steps:
                new_step = MwsStep(
                    mws_part_id=new_mws.id,
                    no=original_step.no,
                    description=original_step.description,
                    status="pending",
                    planMan=original_step.planMan,
                    planHours=original_step.planHours,
                    man="[]",
                    hours="",
                    tech="",
                    insp="",
                )
                new_step.set_details(original_step.get_details())
                db.session.add(new_step)

            db.session.commit()
            return new_part_id, None, 201

        except IntegrityError:
            db.session.rollback()
            current_app.logger.warning(
                f"Race condition terdeteksi saat duplikasi. Mencoba lagi... (Percobaan ke-{attempt + 1})"
            )
            time.sleep(0.05)

    return None, "Gagal menduplikasi MWS karena traffic tinggi. Silakan coba lagi.", 503


def apply_mws_updates(mws_part, data, empty_to_none=False, update_stripping_diff=False):
    """Apply field updates to MwsPart and recalculate derived schedule/performance metrics."""
    if isinstance(mws_part.startDate, str):
        mws_part.startDate = parse_date_string(mws_part.startDate)

    for key, value in data.items():
        if not hasattr(mws_part, key):
            continue

        column = MwsPart.__table__.columns.get(key)
        is_date_field = column is not None and isinstance(column.type, (Date, DateTime))

        if is_date_field:
            date_value = None
            if value:
                date_value = parse_date_string(value)
                if date_value is None:
                    current_app.logger.warning(
                        f"Format tanggal tidak valid untuk {key}: {value}. Diabaikan."
                    )
                    continue
            setattr(mws_part, key, date_value)
        elif key == "customer":
            customer_obj = Customer.query.filter_by(company_name=value).first()
            mws_part.customer_id = customer_obj.id if customer_obj else None
            setattr(mws_part, key, value if (value or not empty_to_none) else None)
        else:
            final_val = (value if value else None) if empty_to_none else value
            setattr(mws_part, key, final_val)

    if "shopArea" in data and data["shopArea"] == "FO":
        mws_part.status = "Form Out"
    elif "shopArea" in data and mws_part.shopArea != "FO":
        update_mws_status(mws_part)

    mws_part.update_schedule_fields()
    mws_part.update_stripping_deadline()
    mws_part.update_tase_stripping_from_deadline()
    mws_part.update_shipping_performance()
    if update_stripping_diff:
        mws_part.update_stripping_selisih()


def build_paginated_mws_query(
    user,
    search_query="",
    status_filter="",
    customers_filter=None,
    shop_areas_filter=None,
):
    """Build filtered and ordered SQLAlchemy query for MwsPart listing."""
    base_query = MwsPart.query

    if getattr(user, "role", None) == "customer":
        base_query = base_query.filter(MwsPart.customer_id == user.id)
    elif getattr(user, "role", None) == "mechanic":
        profile = user.area
        if not profile or not profile.assigned_customers or not profile.assigned_shop_area:
            base_query = base_query.filter(False)
        else:
            if "*" not in profile.assigned_customers:
                base_query = base_query.filter(
                    MwsPart.customer.in_(profile.assigned_customers)
                )
            if "*" not in profile.assigned_shop_area:
                base_query = base_query.filter(
                    MwsPart.shopArea.in_(profile.assigned_shop_area)
                )

    if search_query:
        search_term = f"%{search_query}%"
        base_query = base_query.filter(
            or_(
                MwsPart.tittle.ilike(search_term),
                MwsPart.customer.ilike(search_term),
                MwsPart.partNumber.ilike(search_term),
                MwsPart.iwoNo.ilike(search_term),
                MwsPart.wbsNo.ilike(search_term),
                MwsPart.serialNumber.ilike(search_term),
            )
        )

    if status_filter:
        if status_filter == "fo":
            base_query = base_query.filter(MwsPart.shopArea == "FO")
        else:
            base_query = base_query.filter(MwsPart.status == status_filter)

    if customers_filter:
        base_query = base_query.filter(MwsPart.customer.in_(customers_filter))

    if shop_areas_filter:
        base_query = base_query.filter(MwsPart.shopArea.in_(shop_areas_filter))

    return base_query.order_by(
        MwsPart.is_urgent.desc(),
        MwsPart.urgent_request.desc(),
        desc(MwsPart.iwoDate),
        MwsPart.id.desc(),
    )


def build_print_mws_data(mws_part, steps, users):
    """Format MwsPart and its steps into template context for printing."""
    part_data = {
        "title": mws_part.tittle,
        "jobType": mws_part.jobType,
        "part_number": mws_part.partNumber,
        "customer": mws_part.customer,
        "serial_number": mws_part.serialNumber,
        "iwo_no": mws_part.iwoNo,
        "wbs_no": mws_part.wbsNo,
        "ac_type": mws_part.acType,
        "shop_area": mws_part.shopArea,
        "revision": mws_part.revision,
        "worksheet_no": mws_part.worksheetNo,
        "reference": mws_part.ref,
        "manual_reference": getattr(
            mws_part, "manual_reference", "Chp. 34-12-24, 15 MAY 1987"
        ),
        "steps": [],
        "prepared_by_text": mws_part.preparedBy,
        "prepared_date": mws_part.preparedDate,
        "approved_by_text": mws_part.approvedBy,
        "approved_date": mws_part.approvedDate,
        "verified_by_text": mws_part.verifiedBy,
        "verified_date": mws_part.verifiedDate,
        "start_date": mws_part.startDate,
        "finish_date": mws_part.finishDate,
    }

    for step in steps:
        man_niks = []
        try:
            if step.man and isinstance(step.man, str):
                parsed_man = json.loads(step.man)
                if isinstance(parsed_man, list):
                    man_niks = parsed_man
        except (json.JSONDecodeError, TypeError):
            man_niks = []

        man_names_with_nik = [
            f"{users.get(nik, {'name': 'Unknown'})['name']} ({nik})"
            for nik in man_niks
        ]

        part_data["steps"].append(
            {
                "no": step.no,
                "description": step.description,
                "details": step.get_details(),
                "man_power": {
                    "total": len(man_niks),
                    "names": man_names_with_nik,
                },
                "hours": step.hours or "",
                "technician": step.tech or "",
                "inspector": step.insp or "",
            }
        )

    return part_data


def apply_signature(mws_part, sign_type, user_role):
    """Apply document signature if role is authorized. Returns (ok, error_msg, status_code)."""
    current_date = datetime.now().date()
    if sign_type == "prepared" and user_role in ("admin", "superadmin"):
        mws_part.preparedBy = "Approved"
        mws_part.preparedDate = current_date
        return True, None, 200
    if sign_type == "approved" and user_role in ("admin", "superadmin"):
        mws_part.approvedBy = "Approved"
        mws_part.approvedDate = current_date
        return True, None, 200
    if sign_type == "verified" and user_role == "quality2":
        mws_part.verifiedBy = "Approved"
        mws_part.verifiedDate = current_date
        return True, None, 200
    return False, "Aksi tidak diizinkan untuk peran Anda.", 403


def clear_signature(mws_part, sign_type):
    """Clear a document signature field pair."""
    field_map = {
        "prepared": ("preparedBy", "preparedDate"),
        "approved": ("approvedBy", "approvedDate"),
        "verified": ("verifiedBy", "verifiedDate"),
    }
    if sign_type not in field_map:
        return False
    by_field, date_field = field_map[sign_type]
    setattr(mws_part, by_field, "")
    setattr(mws_part, date_field, None)
    return True
