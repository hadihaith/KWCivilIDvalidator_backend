import hmac
from datetime import date
from runpy import run_path
from unittest.mock import patch

import requests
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
        }
        with patch.dict("os.environ", completed_env, clear=True):
            self.assertIs(run_path(settings_path)["APPWRITE_STATISTICS_ENABLED"], True)


@override_settings(APPWRITE_STATISTICS_ENABLED=False)
class ValidationTests(SimpleTestCase):
    url = "/api/v1/validate/"

    def submit(self, civil_id):
        return self.client.post(self.url, {"civil_id": civil_id}, content_type="application/json")

    def test_matching_checksum_explains_result(self):
        response = self.submit("305060412346")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response.json(), {
            "checksum_matches": True,
            "weighted_sum": 159,
            "remainder": 5,
            "expected_check_digit": 6,
            "entered_check_digit": 6,
            "birth_date_error": None,
            "valid": True,
            "statistics": "disabled",
        })

    def test_mismatch_and_unrepresentable_check_digits(self):
        for civil_id, expected_digit in [
            ("305060412347", 6),
            ("305060400020", None),
            ("305060400070", None),
        ]:
            with self.subTest(civil_id=civil_id):
                response = self.submit(civil_id)
                self.assertEqual(response.status_code, 200)
                self.assertFalse(response.json()["checksum_matches"])
                self.assertFalse(response.json()["valid"])
                self.assertIsNone(response.json()["birth_date_error"])
                self.assertEqual(response.json()["expected_check_digit"], expected_digit)
                self.assertEqual(response.json()["statistics"], "skipped")

    def test_normalizes_digits_and_separators(self):
        response = self.submit("٣٠٥٠-۶۰۴۱ ۲۳۴۶")
        self.assertTrue(response.json()["valid"])

    @patch("validation.birth_date.datetime")
    def test_encoded_birth_date_uses_kuwait_today(self, clock):
        clock.now.return_value.date.return_value = date(2026, 12, 5)

        for number in ["205060400005", "300022900004", "326120500018"]:
            with self.subTest(number=number):
                response = self.submit(number).json()
                self.assertTrue(response["valid"])
                self.assertIsNone(response["birth_date_error"])

        future = self.submit("326120600019").json()
        self.assertTrue(future["checksum_matches"])
        self.assertFalse(future["valid"])
        self.assertEqual(future["birth_date_error"], "future_date")
        self.assertEqual(future["statistics"], "skipped")
        self.assertEqual(clock.now.call_args.args[0].key, "Asia/Kuwait")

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
        self.assertEqual(self.client.post(self.url, {"civil_id": "305060412346"}).status_code, 415)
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
            self.url, {"civil_id": "305060412346"}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.cookies)


class ReverseLookupTests(SimpleTestCase):
    url = "/api/v1/reverse/"

    def submit(self, birth_date):
        return self.client.post(self.url, {"birth_date": birth_date}, content_type="application/json")

    @patch("validation.views.record_validation")
    def test_returns_every_representable_candidate_without_storing_results(self, record):
        response = self.submit("2005-06-04")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])

        result = response.json()
        self.assertEqual(result["prefix"], "3050604")
        candidates = result["candidates"]
        self.assertEqual(candidates[0], "305060400003")
        self.assertEqual(candidates, sorted(set(candidates)))

        weights = (2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
        expected = []
        for serial in range(10_000):
            digits = f"3050604{serial:04d}"
            remainder = sum(int(digit) * weight for digit, weight in zip(digits, weights)) % 11
            if remainder >= 2:
                expected.append(f"{digits}{11 - remainder}")

        self.assertEqual(candidates, expected)
        record.assert_not_called()

    def test_century_boundary_and_leap_day(self):
        for birth_date, prefix in [
            ("1900-01-01", "2000101"),
            ("1999-12-31", "2991231"),
            ("2000-01-01", "3000101"),
            ("2000-02-29", "3000229"),
        ]:
            with self.subTest(birth_date=birth_date):
                response = self.submit(birth_date)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["prefix"], prefix)

    @patch("validation.birth_date.datetime")
    def test_dates_use_the_current_day_in_kuwait(self, clock):
        clock.now.return_value.date.return_value = date(2026, 12, 5)
        self.assertEqual(self.submit("2026-12-05").status_code, 200)
        self.assertEqual(self.submit("2026-12-06").status_code, 400)
        self.assertEqual(clock.now.call_args.args[0].key, "Asia/Kuwait")

    def test_invalid_dates_and_request_shapes(self):
        for birth_date in [None, 20050604, "", "20050604", "2005-6-04", "2005-02-29",
                           "1900-02-29", "1899-12-31", "2100-01-01"]:
            with self.subTest(birth_date=birth_date):
                self.assertEqual(self.submit(birth_date).status_code, 400)

        for invalid_json in ["{", "[]", "null", "{}"]:
            with self.subTest(invalid_json=invalid_json):
                response = self.client.post(self.url, invalid_json, content_type="application/json")
                self.assertEqual(response.status_code, 400)

        self.assertEqual(self.client.post(self.url, " " * 4097, content_type="application/json").status_code, 413)
        self.assertEqual(self.client.post(self.url, {"birth_date": "2005-06-04"}).status_code, 415)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    @override_settings(CORS_ALLOWED_ORIGINS=["https://frontend.example"])
    def test_cors_accepts_the_frontend_origin(self):
        response = self.client.options(self.url, headers={
            "Origin": "https://frontend.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        })
        self.assertEqual(response["Access-Control-Allow-Origin"], "https://frontend.example")
        self.assertIn("content-type", response["Access-Control-Allow-Headers"])


@override_settings(
    APPWRITE_STATISTICS_ENABLED=True,
    APPWRITE_ENDPOINT="https://appwrite.example/v1",
    APPWRITE_PROJECT_ID="test-project",
    APPWRITE_API_KEY="test-key",
    APPWRITE_DATABASE_ID="test-database",
    APPWRITE_TABLE_ID="test-table",
    APPWRITE_FINGERPRINT_SECRET="test-fingerprint-secret-for-tablesdb",
)
class AppwriteTests(SimpleTestCase):
    url = "/api/v1/validate/"

    @patch("validation.statistics.requests.put")
    def test_matching_number_is_stored_plaintext_and_uses_one_row_on_retry(self, put):
        remote = put.return_value.__enter__.return_value
        number = "305060412346"
        fingerprint = hmac.digest(
            b"test-fingerprint-secret-for-tablesdb", number.encode(), "sha256"
        ).hex()

        for status, input_number in [(201, number), (200, "٣٠٥٠ ۶۰۴۱-۲۳۴۶")]:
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
            self.assertEqual(saved["civil_id"], number)
            self.assertNotIn("civil_id_encrypted", saved)
            self.assertNotIn(number, response.content.decode())

        self.assertEqual(put.call_count, 2)

    @patch("validation.statistics.requests.put")
    def test_mismatch_is_skipped_even_when_appwrite_is_enabled(self, put):
        response = self.client.post(
            self.url, {"civil_id": "305060412347"}, content_type="application/json"
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["checksum_matches"])
        self.assertEqual(response.json()["statistics"], "skipped")
        put.assert_not_called()

    @patch("validation.statistics.requests.put")
    def test_invalid_birth_dates_are_skipped_even_when_the_checksum_matches(self, put):
        for number, reason in [
            ("222222222227", "invalid_calendar_date"),
            ("305003000003", "invalid_calendar_date"),
            ("305040000002", "invalid_calendar_date"),
            ("305043100009", "invalid_calendar_date"),
            ("301022900009", "invalid_calendar_date"),
            ("200022900006", "invalid_calendar_date"),
            ("405060400001", "unsupported_century"),
        ]:
            with self.subTest(number=number):
                response = self.client.post(self.url, {"civil_id": number}, content_type="application/json")
                self.assertEqual(response.status_code, 200)
                result = response.json()
                self.assertTrue(result["checksum_matches"])
                self.assertFalse(result["valid"])
                self.assertEqual(result["birth_date_error"], reason)
                self.assertEqual(result["statistics"], "skipped")

        put.assert_not_called()

    @patch("validation.statistics.requests.put")
    def test_appwrite_timeout_preserves_checksum_verdict(self, put):
        put.side_effect = requests.Timeout("upstream details")
        with self.assertLogs("validation.statistics", "WARNING") as logs:
            response = self.client.post(
                self.url, {"civil_id": "305060412346"}, content_type="application/json"
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["checksum_matches"])
        self.assertEqual(response.json()["statistics"], "unconfirmed")
        self.assertNotIn("upstream details", "\n".join(logs.output))
        put.assert_called_once()
