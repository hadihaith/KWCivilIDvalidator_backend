import re


WEIGHTS = (2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
DIGIT_TRANSLATION = str.maketrans(
    "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹",
    "01234567890123456789",
)


def normalize_civil_id(value):
    """Return a 12-character ASCII digit string or None for an invalid input."""
    if not isinstance(value, str):
        return None

    digits = re.sub(r"[\s-]", "", value.translate(DIGIT_TRANSLATION))
    return digits if re.fullmatch(r"[0-9]{12}", digits) else None


def checksum_components(first_eleven):
    weighted_sum = sum(int(digit) * weight for digit, weight in zip(first_eleven, WEIGHTS))
    remainder = weighted_sum % 11
    computed_digit = 11 - remainder
    expected_digit = computed_digit if computed_digit < 10 else None
    return weighted_sum, remainder, expected_digit


def checksum_result(civil_id):
    """Explain the published checksum for a normalized Civil ID number."""
    weighted_sum, remainder, expected_digit = checksum_components(civil_id[:11])
    entered_digit = int(civil_id[-1])

    return {
        "checksum_matches": entered_digit == expected_digit,
        "weighted_sum": weighted_sum,
        "remainder": remainder,
        "expected_check_digit": expected_digit,
        "entered_check_digit": entered_digit,
    }
