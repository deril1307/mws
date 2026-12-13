# type: ignore
from models import Stripping, db
from utils.helpers import clean_optional_str, parse_date_string, parse_optional_int

STRIPPING_STR_FIELDS = (
    "bdp_name",
    "bdp_number",
    "bdp_number_eqv",
    "unit",
    "op_number",
    "defect",
    "mt_number",
    "remark_bdp",
)
STRIPPING_INT_FIELDS = ("qty", "mt_qty")
STRIPPING_DATE_FIELDS = ("op_date", "mt_date")


def create_stripping_record(mws_part, data):
    """Create a Stripping record for an MwsPart and update BDP metrics."""
    kwargs = {"mws_part_id": mws_part.id}
    for field in STRIPPING_STR_FIELDS:
        kwargs[field] = clean_optional_str(data.get(field))
    for field in STRIPPING_INT_FIELDS:
        kwargs[field] = parse_optional_int(data.get(field))
    for field in STRIPPING_DATE_FIELDS:
        kwargs[field] = parse_date_string(data.get(field))

    new_strep = Stripping(**kwargs)
    db.session.add(new_strep)
    db.session.flush()
    mws_part.update_bdp_metrics()
    db.session.commit()
    return new_strep


def update_stripping_record(strep_record, data):
    """Update Stripping record fields and refresh parent MwsPart BDP metrics."""
    for field in STRIPPING_STR_FIELDS:
        if field in data:
            setattr(strep_record, field, data[field] if data[field] else None)
    for field in STRIPPING_INT_FIELDS:
        if field in data:
            setattr(strep_record, field, parse_optional_int(data[field]))
    for field in STRIPPING_DATE_FIELDS:
        if field in data:
            setattr(strep_record, field, parse_date_string(data[field]))

    if strep_record.mws_part:
        strep_record.mws_part.update_bdp_metrics()

    db.session.commit()
    return strep_record


def delete_stripping_record(strep_record):
    """Delete a Stripping record and refresh parent MwsPart BDP metrics."""
    mws_part = strep_record.mws_part
    db.session.delete(strep_record)
    if mws_part:
        mws_part.update_bdp_metrics()
    db.session.commit()
