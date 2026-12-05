import hmac
import logging
from urllib.parse import quote
from uuid import uuid4

import requests
from django.conf import settings
from django.views.decorators.debug import sensitive_variables


logger = logging.getLogger(__name__)


@sensitive_variables("civil_id", "fingerprint")
def record_validation(civil_id, checksum_matches):
    """Attempt a private TablesDB insert and return its status."""
    if not settings.APPWRITE_STATISTICS_ENABLED:
        return "disabled"

    database_id = quote(settings.APPWRITE_DATABASE_ID, safe="")
    table_id = quote(settings.APPWRITE_TABLE_ID, safe="")
    url = f"{settings.APPWRITE_ENDPOINT}/tablesdb/{database_id}/tables/{table_id}/rows"
    fingerprint = hmac.digest(
        settings.APPWRITE_FINGERPRINT_SECRET.encode("utf-8"),
        civil_id.encode("ascii"),
        "sha256",
    ).hex()

    try:
        with requests.post(
            url,
            headers={
                "X-Appwrite-Project": settings.APPWRITE_PROJECT_ID,
                "X-Appwrite-Key": settings.APPWRITE_API_KEY,
            },
            json={
                "rowId": uuid4().hex,
                "data": {
                    "id_fingerprint": fingerprint,
                    "checksum_matches": checksum_matches,
                },
                "permissions": [],
            },
            timeout=(3, 5),
            allow_redirects=False,
            stream=True,
        ) as response:
            if response.status_code == 201:
                return "recorded"
            logger.warning("Appwrite statistics write was not confirmed (HTTP %s).", response.status_code)
    except requests.RequestException as exc:
        logger.warning("Appwrite statistics write was not confirmed (%s).", type(exc).__name__)

    return "unconfirmed"
