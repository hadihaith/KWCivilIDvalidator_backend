import hmac
import logging
from urllib.parse import quote

import requests
from cryptography.fernet import Fernet
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from .appwrite_client import get_appwrite_client


logger = logging.getLogger(__name__)


@sensitive_variables("civil_id", "plaintext", "encrypted_id", "fingerprint", "client")
def record_validation(civil_id, checksum_matches):
    """Save a checksum match as an encrypted record in private TablesDB storage."""
    if not checksum_matches:
        return "skipped"

    if not settings.APPWRITE_STATISTICS_ENABLED:
        return "disabled"

    client = get_appwrite_client()
    database_id = quote(settings.APPWRITE_DATABASE_ID, safe="")
    table_id = quote(settings.APPWRITE_TABLE_ID, safe="")
    plaintext = civil_id.encode("ascii")
    fingerprint = hmac.digest(
        settings.APPWRITE_FINGERPRINT_SECRET.encode("utf-8"), plaintext, "sha256"
    ).hex()
    encrypted_id = Fernet(settings.APPWRITE_ID_ENCRYPTION_KEY).encrypt(plaintext).decode("ascii")
    # Appwrite limits row IDs to 36 characters. Use a stable ID for retries.
    row_id = fingerprint[:36]
    url = f"{settings.APPWRITE_ENDPOINT}/tablesdb/{database_id}/tables/{table_id}/rows/{row_id}"

    try:
        with requests.put(
            url,
            headers={
                **client.get_headers(),
                "content-type": "application/json",
                "x-appwrite-project": client.get_config("project"),
            },
            json={
                "data": {
                    "id_fingerprint": fingerprint,
                    "civil_id_encrypted": encrypted_id,
                },
                "permissions": [],
            },
            timeout=(3, 5),
            allow_redirects=False,
            stream=True,
        ) as response:
            if response.status_code in {200, 201}:
                return "recorded"
            logger.warning("Appwrite statistics write was not confirmed (HTTP %s).", response.status_code)
    except requests.RequestException as exc:
        logger.warning("Appwrite statistics write was not confirmed (%s).", type(exc).__name__)

    return "unconfirmed"
