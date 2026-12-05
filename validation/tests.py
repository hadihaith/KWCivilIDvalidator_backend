import hmac
from io import StringIO
from runpy import run_path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests
from appwrite.enums.column_status import ColumnStatus
from appwrite.exception import AppwriteException
from cryptography.fernet import Fernet
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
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
)
class AppwriteTests(SimpleTestCase):
    url = "/api/v1/validate/"

    @patch("validation.statistics.requests.put")
    def test_matching_number_is_stored_plaintext_and_uses_one_row_on_retry(self, put):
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
            self.assertEqual(saved["civil_id"], number)
            self.assertNotIn("civil_id_encrypted", saved)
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


@override_settings(
    APPWRITE_ENDPOINT="https://appwrite.example/v1",
    APPWRITE_PROJECT_ID="test-project",
    APPWRITE_API_KEY="test-key",
    APPWRITE_DATABASE_ID="test-database",
    APPWRITE_TABLE_ID="test-table",
    APPWRITE_ID_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
)
class CivilIdMigrationTests(SimpleTestCase):
    command_path = "validation.management.commands.migrate_civil_ids"

    def setUp(self):
        self.number = "000000000027"
        self.token = Fernet(settings.APPWRITE_ID_ENCRYPTION_KEY).encrypt(
            self.number.encode("ascii")
        ).decode("ascii")
        self.tables = MagicMock()
        self.tables.list_columns.return_value = SimpleNamespace(columns=[
            SimpleNamespace(key="id_fingerprint", status=ColumnStatus.AVAILABLE, encrypt=False),
            SimpleNamespace(key="civil_id", status=ColumnStatus.AVAILABLE, encrypt=False),
            SimpleNamespace(key="civil_id_encrypted", status=ColumnStatus.AVAILABLE, encrypt=False),
        ])
        self.tables.list_rows.return_value = SimpleNamespace(rows=[
            SimpleNamespace(id="row-legacy", data={"civil_id_encrypted": self.token}),
            SimpleNamespace(id="row-plain", data={"civil_id": "000000000028"}),
        ])

        service_patcher = patch(f"{self.command_path}.TablesDB", return_value=self.tables)
        client_patcher = patch(f"{self.command_path}.get_appwrite_client")
        service_patcher.start()
        client_patcher.start()
        self.addCleanup(service_patcher.stop)
        self.addCleanup(client_patcher.stop)

    def test_backfill_writes_plaintext_without_printing_ids(self):
        out = StringIO()
        call_command("migrate_civil_ids", stdout=out, stderr=StringIO())

        self.tables.update_row.assert_called_once_with(
            "test-database",
            "test-table",
            "row-legacy",
            data={"civil_id": self.number},
        )
        self.assertNotIn(self.number, out.getvalue())
        self.assertNotIn(self.token, out.getvalue())

    def test_creates_plaintext_column_when_missing(self):
        self.tables.list_columns.side_effect = [
            SimpleNamespace(columns=[
                SimpleNamespace(key="id_fingerprint", status=ColumnStatus.AVAILABLE, encrypt=False),
                SimpleNamespace(key="civil_id_encrypted", status=ColumnStatus.AVAILABLE, encrypt=False),
            ]),
            SimpleNamespace(columns=[
                SimpleNamespace(key="id_fingerprint", status=ColumnStatus.AVAILABLE, encrypt=False),
                SimpleNamespace(key="civil_id", status=ColumnStatus.AVAILABLE, encrypt=False),
                SimpleNamespace(key="civil_id_encrypted", status=ColumnStatus.AVAILABLE, encrypt=False),
            ]),
        ]

        call_command("migrate_civil_ids", stdout=StringIO(), stderr=StringIO())

        self.tables.create_varchar_column.assert_called_once_with(
            "test-database",
            "test-table",
            "civil_id",
            12,
            required=False,
            encrypt=False,
            description="Normalized plaintext Kuwait Civil ID.",
        )

    def test_dry_run_reports_without_writing(self):
        out = StringIO()
        call_command("migrate_civil_ids", "--dry-run", stdout=out, stderr=StringIO())

        self.tables.update_row.assert_not_called()
        self.assertIn("would migrate 1", out.getvalue())

    def test_drop_legacy_removes_encrypted_column(self):
        out = StringIO()
        with patch(f"{self.command_path}.Command._wait_for_column"):
            call_command(
                "migrate_civil_ids", "--drop-legacy", stdout=out, stderr=StringIO()
            )

        self.tables.delete_column.assert_called_once_with(
            "test-database", "test-table", "civil_id_encrypted"
        )
        self.assertIn("Deleted the legacy civil_id_encrypted column", out.getvalue())

    def test_drop_legacy_is_refused_after_a_failed_backfill(self):
        self.tables.update_row.side_effect = AppwriteException("upstream details")

        with self.assertRaisesMessage(CommandError, "Migration incomplete"):
            call_command("migrate_civil_ids", "--drop-legacy", stdout=StringIO(), stderr=StringIO())

        self.tables.delete_column.assert_not_called()

    def test_dry_run_and_drop_legacy_cannot_be_combined(self):
        with self.assertRaisesMessage(CommandError, "cannot be used together"):
            call_command(
                "migrate_civil_ids", "--dry-run", "--drop-legacy",
                stdout=StringIO(), stderr=StringIO(),
            )
