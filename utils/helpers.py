# type: ignore
from datetime import date, datetime, timedelta
import pytz
from flask import current_app, jsonify, render_template

from config.constants import ALLOWED_EXTENSIONS
from models import MwsPart, MwsStep, User


def check_mws_readiness(mws_part):
    """Check whether MWS has been prepared and approved before execution."""
    if not mws_part.preparedBy or not mws_part.approvedBy:
        return (
            False,
            jsonify({
                "success": False,
                "error": (
                    'MWS harus ditandatangani oleh "Prepared By" (Admin) dan '
                    '"Approved By" (Superadmin) sebelum pengerjaan dapat dimulai.'
                ),
            }),
            403,
        )
    return True, None, None


def get_default_data():
    """Generate default data structure for template compatibility."""
    return {"parts": {}}


def calculate_working_days_deadline(start_date, days):
    """Calculate deadline by adding N weekdays starting from start_date."""
    if not isinstance(start_date, (datetime, date)):
        return None
    deadline = start_date
    work_days_added = 0
    while work_days_added < days:
        deadline += timedelta(days=1)
        if deadline.weekday() < 5:
            work_days_added += 1
    return deadline


def update_mws_status(mws_part):
    """Recalculate MWS status, currentStep, finishDate, and progress percentage."""
    all_steps = MwsStep.query.filter_by(mws_part_id=mws_part.id).all()

    if not all_steps:
        mws_part.status = "pending"
        mws_part.currentStep = 0
        mws_part.finishDate = None
        return

    completed_steps = [s for s in all_steps if s.status == "completed"]
    in_progress_steps = [s for s in all_steps if s.status == "in_progress"]

    if len(completed_steps) == len(all_steps):
        mws_part.status = "completed"
        mws_part.currentStep = len(all_steps)
        if not mws_part.finishDate:
            mws_part.finishDate = datetime.now().date()
    elif in_progress_steps or completed_steps:
        mws_part.status = "in_progress"
        mws_part.finishDate = None
        if in_progress_steps:
            mws_part.currentStep = min(s.no for s in in_progress_steps)
        else:
            mws_part.currentStep = max(s.no for s in completed_steps) + 1
    else:
        mws_part.status = "pending"
        mws_part.currentStep = 1
        mws_part.finishDate = None

    mws_part.update_progress_percentage()


def generate_iwo_number():
    """Generate sequential YYMM-XXXXX IWO number in Asia/Jakarta timezone."""
    try:
        jakarta_tz = pytz.timezone("Asia/Jakarta")
        now_in_jakarta = datetime.now(jakarta_tz)
        current_year_month = now_in_jakarta.strftime("%y%m")

        last_mws = (
            MwsPart.query.filter(MwsPart.iwoNo.like(f"{current_year_month}-%"))
            .order_by(MwsPart.iwoNo.desc())
            .first()
        )

        new_sequence = 1
        if last_mws and last_mws.iwoNo:
            try:
                last_sequence = int(last_mws.iwoNo.split("-")[1])
                new_sequence = last_sequence + 1
            except (IndexError, ValueError) as exc:
                current_app.logger.error(f"Format iwoNo tidak valid: {last_mws.iwoNo}. Error: {exc}")
                new_sequence = 1

        return f"{current_year_month}-{new_sequence:05d}"
    except Exception as exc:
        current_app.logger.error(f"Gagal membuat nomor IWO: {exc}")
        return f"ERR-{datetime.now().strftime('%y%m%d%H%M%S')}"


def render_error_page(error):
    """Render standardized HTML error page for HTTP status codes."""
    error_map = {
        403: ("Akses Ditolak", "Anda tidak memiliki izin untuk mengakses halaman ini."),
        404: (
            "Halaman Tidak Ditemukan",
            "Maaf, kami tidak dapat menemukan halaman yang Anda cari. Mungkin URL salah ketik.",
        ),
        429: (
            "Terlalu Banyak Request",
            "Anda telah mengirim terlalu banyak request. Silakan tunggu sebentar sebelum mencoba lagi.",
        ),
        500: (
            "Terjadi Masalah di Server",
            "Tim kami telah diberitahu tentang masalah ini. Silakan coba lagi nanti.",
        ),
    }

    error_code = error if isinstance(error, int) else getattr(error, "code", 500)
    error_title, error_message = error_map.get(error_code, error_map[500])
    return (
        render_template(
            "errors/error.html",
            error_code=error_code,
            error_title=error_title,
            error_message=error_message,
        ),
        error_code,
    )


def get_users_from_db():
    """Return all users keyed by NIK as dictionaries."""
    try:
        all_users = User.query.all()
        return {user.nik: user.to_dict() for user in all_users}
    except Exception as exc:
        current_app.logger.error(f"Error getting users: {exc}")
        return {}


def is_mechanic_on_active_step(nik):
    """Check whether mechanic NIK is assigned to any uncompleted step."""
    nik_pattern = f'"{nik}"'
    active_step = MwsStep.query.filter(
        MwsStep.man.contains(nik_pattern),
        MwsStep.status != "completed",
    ).first()
    return active_step is not None


def allowed_file(filename):
    """Check whether filename has an allowed upload extension."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def parse_date_string(value):
    """Parse YYYY-MM-DD date string into date object, returning None on invalid/empty."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not value or not str(value).strip():
        return None
    try:
        return datetime.strptime(str(value).strip(), "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def parse_optional_int(value):
    """Parse integer value or return None if blank/invalid."""
    if value is None or not str(value).strip():
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def clean_optional_str(value):
    """Strip string value and return None when empty."""
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None
