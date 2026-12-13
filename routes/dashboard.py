# type: ignore
from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

from extensions import limiter
from models import Customer, MwsPart
from services.dashboard_service import (
    get_active_users_count,
    get_dashboard_notifications,
    get_distinct_customers,
    get_distinct_shop_areas,
    get_mechanic_notifications,
    prepare_chart_data,
)
from utils.decorators import require_role
from utils.helpers import get_users_from_db, render_error_page

dashboard_bp = Blueprint("dashboard", __name__)

ROLE_DASHBOARD_MAP = {
    "admin": "dashboard.admin_dashboard",
    "mechanic": "dashboard.mechanic_dashboard",
    "quality1": "dashboard.quality1_dashboard",
    "quality2": "dashboard.quality2_dashboard",
    "superadmin": "dashboard.superadmin_dashboard",
}


def _render_staff_dashboard(template_name, notification_flags, extra_tracking_context=None):
    """Shared handler for analytics and tracking views across staff dashboards."""
    try:
        view_mode = request.args.get("view", "tracking")
        users = get_users_from_db()
        notifications = get_dashboard_notifications(**notification_flags)

        if view_mode == "analytics":
            parts = MwsPart.query.all()
            parts_dict = {part.part_id: part.to_dict() for part in parts}
            chart_context = prepare_chart_data(parts_dict)
            return render_template(
                "components/dashboard_page.html",
                parts=parts_dict,
                users=users,
                context=chart_context,
                user=current_user,
                **notifications,
            )

        context = {
            "parts": {},
            "users": users,
            "user": current_user,
            "all_customers": get_distinct_customers(),
            "all_shop_areas": get_distinct_shop_areas(),
            **notifications,
        }
        if extra_tracking_context:
            context.update(extra_tracking_context)

        return render_template(template_name, **context)
    except Exception as exc:
        current_app.logger.error(f"Error rendering dashboard {template_name}: {exc}", exc_info=True)
        return render_error_page(500)


@dashboard_bp.route("/customer-dashboard")
@login_required
@limiter.limit("80 per minute")
def customer_dashboard():
    if not isinstance(current_user, Customer):
        flash("Akses tidak diizinkan.", "error")
        return redirect(url_for("auth.logout"))

    mws_for_customer = MwsPart.query.filter(MwsPart.customer_id == current_user.id).all()
    parts_dict = {part.part_id: part.to_dict() for part in mws_for_customer}
    users = get_users_from_db()
    return render_template(
        "customer/customer_dashboard.html",
        parts=parts_dict,
        users=users,
    )


@dashboard_bp.route("/dashboard")
@login_required
@limiter.limit("60 per minute")
def dashboard():
    return redirect(url_for("dashboard.role_dashboard"))


@dashboard_bp.route("/role-dashboard")
@login_required
@limiter.limit("80 per minute")
def role_dashboard():
    role = getattr(current_user, "role", None)
    if role in ROLE_DASHBOARD_MAP:
        return redirect(url_for(ROLE_DASHBOARD_MAP[role]))
    flash("Role tidak dikenali!", "error")
    return redirect(url_for("auth.logout"))


@dashboard_bp.route("/superadmin-dashboard")
@require_role("superadmin")
@limiter.limit("80 per minute")
def superadmin_dashboard():
    return _render_staff_dashboard(
        "user/superadmin/superadmin_dashboard.html",
        notification_flags={
            "include_urgent": True,
            "include_prepared": True,
            "include_unverified": True,
            "include_unapproved": True,
        },
        extra_tracking_context={"active_users_count": get_active_users_count()},
    )


@dashboard_bp.route("/admin-dashboard")
@require_role("admin")
@limiter.limit("80 per minute")
def admin_dashboard():
    return _render_staff_dashboard(
        "user/admin/admin_dashboard.html",
        notification_flags={
            "include_urgent": True,
            "include_prepared": True,
            "include_unverified": True,
            "include_unapproved": True,
        },
    )


@dashboard_bp.route("/mechanic-dashboard")
@require_role("mechanic")
@limiter.limit("80 per minute")
def mechanic_dashboard():
    try:
        view_mode = request.args.get("view", "tracking")
        users = get_users_from_db()
        notifications = get_mechanic_notifications(current_user.area)

        if view_mode == "analytics":
            all_parts = MwsPart.query.all()
            all_parts_dict = {part.part_id: part.to_dict() for part in all_parts}
            chart_context = prepare_chart_data(all_parts_dict)
            return render_template(
                "components/dashboard_page.html",
                parts=all_parts_dict,
                users=users,
                notifications=notifications,
                context=chart_context,
                user=current_user,
            )

        show_popup = session.pop("show_new_task_popup", False)
        if not notifications:
            show_popup = False

        return render_template(
            "user/mechanic/mechanic_dashboard.html",
            parts={},
            users=users,
            notifications=notifications,
            show_popup=show_popup,
            user=current_user,
            all_customers=get_distinct_customers(),
            all_shop_areas=get_distinct_shop_areas(),
        )
    except Exception as exc:
        current_app.logger.error(f"Error rendering mechanic dashboard: {exc}", exc_info=True)
        return render_error_page(500)


@dashboard_bp.route("/quality1-dashboard")
@require_role("quality1")
@limiter.limit("80 per minute")
def quality1_dashboard():
    return _render_staff_dashboard(
        "user/quality/quality1_dashboard.html",
        notification_flags={
            "include_prepared": True,
            "include_unverified": True,
            "include_unapproved": True,
        },
    )


@dashboard_bp.route("/quality2-dashboard")
@require_role("quality2")
@limiter.limit("80 per minute")
def quality2_dashboard():
    return _render_staff_dashboard(
        "user/quality/quality2_dashboard.html",
        notification_flags={"include_unverified": True},
    )
