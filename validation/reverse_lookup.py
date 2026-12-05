from .checksum import checksum_components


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
