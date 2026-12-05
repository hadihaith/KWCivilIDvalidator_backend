from datetime import date, datetime
from zoneinfo import ZoneInfo


CENTURY_START = {"2": 1900, "3": 2000}
FIRST_SUPPORTED_YEAR = 1900
LAST_SUPPORTED_YEAR = 2099
KUWAIT_TIME_ZONE = ZoneInfo("Asia/Kuwait")


def parse_birth_date(value):
    """Accept only a supported calendar date in YYYY-MM-DD format."""
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        birth_date = date.fromisoformat(value)
    except ValueError:
        return None
    if birth_date.isoformat() != value:
        return None
    if not FIRST_SUPPORTED_YEAR <= birth_date.year <= LAST_SUPPORTED_YEAR:
        return None
    if is_future(birth_date):
        return None
    return birth_date


def is_future(birth_date):
    return birth_date > datetime.now(KUWAIT_TIME_ZONE).date()


def encoded_birth_date_error(civil_id):
    """Check the date encoded in a normalized Civil ID."""
    century = CENTURY_START.get(civil_id[0])
    if century is None:
        return "unsupported_century"

    try:
        birth_date = date(century + int(civil_id[1:3]), int(civil_id[3:5]), int(civil_id[5:7]))
    except ValueError:
        return "invalid_calendar_date"

    return "future_date" if is_future(birth_date) else None
