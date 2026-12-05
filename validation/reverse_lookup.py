from datetime import date, datetime
from zoneinfo import ZoneInfo

from .checksum import checksum_components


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
    if birth_date > datetime.now(KUWAIT_TIME_ZONE).date():
        return None
    return birth_date


def possible_civil_ids(birth_date):
    century = 2 if birth_date.year < 2000 else 3
    prefix = f"{century}{birth_date.year % 100:02d}{birth_date.month:02d}{birth_date.day:02d}"
    candidates = []

    for serial in range(10_000):
        first_eleven = f"{prefix}{serial:04d}"
        _, _, check_digit = checksum_components(first_eleven)
        if check_digit is not None:
            candidates.append(f"{first_eleven}{check_digit}")

    return {"prefix": prefix, "candidates": candidates}
