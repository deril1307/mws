# type: ignore
from datetime import datetime, timedelta, timezone
from sqlalchemy import or_

from models import MwsPart, User, db


def get_distinct_customers():
    """Return sorted list of non-empty distinct customer names from MwsPart."""
    rows = (
        db.session.query(MwsPart.customer)
        .filter(MwsPart.customer.isnot(None))
        .distinct()
        .order_by(MwsPart.customer)
        .all()
    )
    return [row[0] for row in rows if row[0]]


def get_distinct_shop_areas():
    """Return sorted list of non-empty distinct shop areas from MwsPart."""
    rows = (
        db.session.query(MwsPart.shopArea)
        .filter(MwsPart.shopArea.isnot(None))
        .distinct()
        .order_by(MwsPart.shopArea)
        .all()
    )
    return [row[0] for row in rows if row[0]]


def prepare_chart_data(parts_dict):
    """Aggregate MWS counts by normalized status for dashboard charts."""
    status_counts = {
        "Open": 0,
        "In Progress": 0,
        "Pending": 0,
        "Completed": 0,
        "Closed": 0,
    }
    for part in parts_dict.values():
        raw_status = part.get("status", "Unknown") or "Unknown"
        normalized = raw_status.replace("_", " ").title()
        if normalized in status_counts:
            status_counts[normalized] += 1
    return {
        "labels": list(status_counts.keys()),
        "data": list(status_counts.values()),
    }


def get_dashboard_notifications(
    include_urgent=False,
    include_prepared=False,
    include_unverified=False,
    include_unapproved=False,
):
    """Fetch notification task lists requested by a role dashboard."""
    result = {}
    if include_urgent:
        result["urgent_requests"] = MwsPart.query.filter_by(
            urgent_request=True, is_urgent=False
        ).all()
    if include_prepared:
        result["prepared_by_tasks"] = MwsPart.query.filter(
            or_(MwsPart.preparedBy == "", MwsPart.preparedBy.is_(None))
        ).all()
    if include_unverified:
        result["unverified_tasks"] = MwsPart.query.filter(
            or_(MwsPart.verifiedBy == "", MwsPart.verifiedBy.is_(None))
        ).all()
    if include_unapproved:
        result["unapproved_tasks"] = MwsPart.query.filter(
            or_(MwsPart.approvedBy == "", MwsPart.approvedBy.is_(None))
        ).all()
    return result


def get_mechanic_notifications(profile):
    """Fetch active/pending MWS notifications matching mechanic's assigned area."""
    if not profile or not profile.assigned_customers or not profile.assigned_shop_area:
        return []

    query = MwsPart.query.filter(MwsPart.status.in_(["pending", "in_progress"]))
    if "*" not in profile.assigned_customers:
        query = query.filter(MwsPart.customer.in_(profile.assigned_customers))
    if "*" not in profile.assigned_shop_area:
        query = query.filter(MwsPart.shopArea.in_(profile.assigned_shop_area))

    return query.order_by(MwsPart.is_urgent.desc(), MwsPart.status.asc()).all()


def get_active_users_count(minutes=5):
    """Count users seen within the last N minutes."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    return User.query.filter(User.last_seen > cutoff).count()
