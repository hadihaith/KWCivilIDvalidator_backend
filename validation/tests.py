import hmac
import json
from runpy import run_path
from unittest.mock import patch

import requests
from cryptography.fernet import Fernet
from django.conf import settings
from django.test import Client, SimpleTestCase, override_settings


class DeploymentSettingsTests(SimpleTestCase):
    def test_partial_appwrite_setup_allows_django_startup(self):
        production_env = {
            "VERCEL_ENV": "production",
            "VERCEL_PROJECT_PRODUCTION_URL": "api.example",
            "DJANGO_SECRET_KEY": "test-only-signing-key",
            "APPWRITE_ENDPOINT": "https://appwrite.example/v1",
            "APPWRITE_PROJECT_ID": "test-project",
            "APPWRITE_API_KEY": "test-key",
            "APPWRITE_DATABASE_ID": "test-database",
        }
        settings_path = str(settings.BASE_DIR / "config" / "settings.py")
        with patch.dict("os.environ", production_env, clear=True):
            self.assertIs(run_path(settings_path)["APPWRITE_STATISTICS_ENABLED"], False)

        completed_env = {
            **production_env,
            "APPWRITE_TABLE_ID": "test-table",
            "APPWRITE_FINGERPRINT_SECRET": "test-only-fingerprint-secret-value",
            "APPWRITE_ID_ENCRYPTION_KEY": Fernet.generate_key().decode("ascii"),
        }
        with patch.dict("os.environ", completed_env, clear=True):
            self.assertIs(run_path(settings_path)["APPWRITE_STATISTICS_ENABLED"], True)


@override_settings(APPWRITE_STATISTICS_ENABLED=False)
class ValidationTests(SimpleTestCase):
    url = "/api/v1/validate/"

    def submit(self, civil_id):
        return self.client.post(self.url, {"civil_id": civil_id}, content_type="application/json")

    def test_matching_checksum_explains_result(self):
        response = self.submit("000000000027")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response.json(), {
            "checksum_matches": True,
            "weighted_sum": 4,
            "remainder": 4,
            "expected_check_digit": 7,
            "entered_check_digit": 7,
            "statistics": "disabled",
        })

    def test_mismatch_and_unrepresentable_check_digits(self):
        for civil_id, expected_digit in [
            ("000000000028", 7),
            ("000000000000", None),
            ("010000000000", None),
        ]:
            with self.subTest(civil_id=civil_id):
                response = self.submit(civil_id)
                self.assertEqual(response.status_code, 200)
                self.assertIs(response.json()["checksum_matches"], False)
                self.assertEqual(response.json()["expected_check_digit"], expected_digit)
                self.assertEqual(response.json()["statistics"], "skipped")

    def test_normalized_digits_preserve_leading_zeroes(self):
        response = self.submit("٠٠٠٠-۰۰۰۰ ۰۰۲۷")
        self.assertTrue(response.json()["checksum_matches"])

    @patch("validation.views.record_validation")
    def test_invalid_requests_do_not_create_statistics(self, record):
        for invalid_id in [27, "123", "0000000000270", "a000000000027", None]:
            with self.subTest(invalid_id=invalid_id):
                self.assertEqual(self.submit(invalid_id).status_code, 400)

        for invalid_json in ["{", "[]", "null"]:
            with self.subTest(invalid_json=invalid_json):
                response = self.client.post(self.url, invalid_json, content_type="application/json")
                self.assertEqual(response.status_code, 400)

        large_request = self.client.post(self.url, " " * 4097, content_type="application/json")
        self.assertEqual(large_request.status_code, 413)
        self.assertEqual(self.client.post(self.url, {"civil_id": "000000000027"}).status_code, 415)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        record.assert_not_called()

    @override_settings(CORS_ALLOWED_ORIGINS=["https://frontend.example"])
    def test_cors_preflight_only_accepts_configured_origin(self):
        headers = {
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        }
        allowed = self.client.options(
            self.url, headers={**headers, "Origin": "https://frontend.example"}
        )
        self.assertEqual(allowed["Access-Control-Allow-Origin"], "https://frontend.example")
        self.assertIn("content-type", allowed["Access-Control-Allow-Headers"])
        self.assertNotIn("Access-Control-Allow-Credentials", allowed)

        denied = self.client.options(
            self.url, headers={**headers, "Origin": "https://other.example"}
        )
        self.assertNotIn("Access-Control-Allow-Origin", denied)

    def test_health_does_not_require_appwrite(self):
        with patch("validation.statistics.requests.put") as put:
            self.assertEqual(self.client.get("/health/").json(), {"status": "ok"})
            put.assert_not_called()

    def test_json_validation_is_sessionless(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            self.url, {"civil_id": "000000000027"}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.cookies)


@override_settings(
    APPWRITE_STATISTICS_ENABLED=True,
    APPWRITE_ENDPOINT="https://appwrite.example/v1",
    APPWRITE_PROJECT_ID="test-project",
    APPWRITE_API_KEY="test-key",
    APPWRITE_DATABASE_ID="test-database",
    APPWRITE_TABLE_ID="test-table",
    APPWRITE_FINGERPRINT_SECRET="test-fingerprint-secret-for-tablesdb",
    APPWRITE_ID_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
)
class AppwriteTests(SimpleTestCase):
    url = "/api/v1/validate/"

    @patch("validation.statistics.requests.put")
    def test_matching_number_is_encrypted_and_uses_one_row_on_retry(self, put):
        remote = put.return_value.__enter__.return_value
        number = "000000000027"
        fingerprint = hmac.digest(
            b"test-fingerprint-secret-for-tablesdb", number.encode(), "sha256"
        ).hex()

        for status, input_number in [(201, number), (200, "٠٠٠٠ ۰۰۰۰-۰۰۲۷")]:
            remote.status_code = status
            response = self.client.post(self.url, {"civil_id": input_number}, content_type="application/json")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["statistics"], "recorded")

            url, = put.call_args.args
            kwargs = put.call_args.kwargs
            self.assertEqual(
                url,
                "https://appwrite.example/v1/tablesdb/test-database/tables/test-table/rows/"
                + fingerprint[:36],
            )
            headers = kwargs["headers"]
            self.assertEqual(headers["x-appwrite-project"], "test-project")
            self.assertEqual(headers["x-appwrite-key"], "test-key")
            self.assertEqual(headers["content-type"], "application/json")
            self.assertEqual(kwargs["timeout"], (3, 5))
            self.assertFalse(kwargs["allow_redirects"])
            self.assertEqual(kwargs["json"]["permissions"], [])
            saved = kwargs["json"]["data"]
            self.assertEqual(saved["id_fingerprint"], fingerprint)
            token = saved["civil_id_encrypted"].encode("ascii")
            self.assertEqual(Fernet(settings.APPWRITE_ID_ENCRYPTION_KEY).decrypt(token), number.encode())
            self.assertNotIn(number, json.dumps(kwargs["json"]))
            self.assertNotIn(number, response.content.decode())

        self.assertEqual(put.call_count, 2)

    @patch("validation.statistics.requests.put")
    def test_mismatch_is_skipped_even_when_appwrite_is_enabled(self, put):
        response = self.client.post(
            self.url, {"civil_id": "000000000028"}, content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["checksum_matches"])
        self.assertEqual(response.json()["statistics"], "skipped")
        put.assert_not_called()

    @patch("validation.statistics.requests.put")
    def test_appwrite_timeout_preserves_checksum_verdict(self, put):
        put.side_effect = requests.Timeout("upstream details")
        with self.assertLogs("validation.statistics", "WARNING") as logs:
            response = self.client.post(
                self.url, {"civil_id": "000000000027"}, content_type="application/json"
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["checksum_matches"])
        self.assertEqual(response.json()["statistics"], "unconfirmed")
        self.assertNotIn("upstream details", "\n".join(logs.output))
        put.assert_called_once()
