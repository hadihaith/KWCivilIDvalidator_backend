import time

from appwrite.enums.column_status import ColumnStatus
from appwrite.exception import AppwriteException
from appwrite.query import Query
from appwrite.services.tables_db import TablesDB
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from validation.appwrite_client import get_appwrite_client
from validation.checksum import normalize_civil_id


CIVIL_ID_COLUMN = "civil_id"
LEGACY_COLUMN = "civil_id_encrypted"
PAGE_SIZE = 100
COLUMN_TIMEOUT_SECONDS = 60


class Command(BaseCommand):
    help = (
        "Backfill normalized plaintext Civil IDs into the private Appwrite table "
        "and optionally remove the legacy encrypted column."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report schema and row changes without writing to Appwrite.",
        )
        parser.add_argument(
            "--drop-legacy",
            action="store_true",
            help="Delete the civil_id_encrypted column after a complete backfill.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        drop_legacy = options["drop_legacy"]
        if dry_run and drop_legacy:
            raise CommandError("--dry-run and --drop-legacy cannot be used together.")
        if drop_legacy:
            self.stdout.write(self.style.WARNING(
                "The legacy encrypted column will be deleted after a successful backfill. "
                "Make sure no older backend instance is still writing encrypted rows."
            ))

        self._require_settings()
        self.fernet = None

        try:
            tables = TablesDB(get_appwrite_client())
            self.stdout.write(
                f"Database {settings.APPWRITE_DATABASE_ID}, table {settings.APPWRITE_TABLE_ID}."
            )
            self._prepare_column(tables, dry_run)
            counts = self._backfill(tables, dry_run)
            self._report(counts, dry_run)

            if not dry_run and (counts["failed"] or counts["missing"]):
                raise CommandError(
                    "Migration incomplete; the legacy column was kept. "
                    "Resolve the rows reported above and rerun the command."
                )

            if drop_legacy:
                self._drop_legacy(tables)
            elif not dry_run:
                self.stdout.write(
                    "Verify the backfill, then rerun with --drop-legacy to remove the "
                    "encrypted column."
                )
        except AppwriteException as exc:
            raise CommandError(f"Appwrite request failed: {exc}") from exc

    @staticmethod
    def _require_settings():
        required = (
            "APPWRITE_ENDPOINT",
            "APPWRITE_PROJECT_ID",
            "APPWRITE_API_KEY",
            "APPWRITE_DATABASE_ID",
            "APPWRITE_TABLE_ID",
        )
        missing = [name for name in required if not getattr(settings, name, "")]
        if missing:
            raise CommandError(
                "Set the Appwrite settings required for migration: " + ", ".join(missing)
            )

    def _prepare_column(self, tables, dry_run):
        column = self._find_column(tables, CIVIL_ID_COLUMN)
        if column is None:
            if dry_run:
                self.stdout.write("Would create the civil_id varchar(12) column.")
                return

            tables.create_varchar_column(
                settings.APPWRITE_DATABASE_ID,
                settings.APPWRITE_TABLE_ID,
                CIVIL_ID_COLUMN,
                12,
                required=False,
                encrypt=False,
                description="Normalized plaintext Kuwait Civil ID.",
            )
            self._wait_for_column(tables, CIVIL_ID_COLUMN, present=True)
            self.stdout.write(self.style.SUCCESS(
                "Created the civil_id varchar(12) column."
            ))
            return

        if column.encrypt:
            raise CommandError(
                "The civil_id column exists with encryption enabled. Delete and recreate "
                "it with column encryption disabled before migrating."
            )

        if self._column_status(column) != ColumnStatus.AVAILABLE.value:
            self._wait_for_column(tables, CIVIL_ID_COLUMN, present=True)
        self.stdout.write("Using the existing civil_id column.")

    def _backfill(self, tables, dry_run):
        counts = {
            "rows": 0,
            "migrated": 0,
            "already_plaintext": 0,
            "missing": 0,
            "failed": 0,
        }
        cursor = None

        while True:
            queries = [Query.limit(PAGE_SIZE), Query.order_asc("$id")]
            if cursor:
                queries.append(Query.cursor_after(cursor))
            page = tables.list_rows(
                settings.APPWRITE_DATABASE_ID,
                settings.APPWRITE_TABLE_ID,
                queries=queries,
            )
            if not page.rows:
                break

            for row in page.rows:
                counts["rows"] += 1
                data = row.data or {}

                if data.get(CIVIL_ID_COLUMN):
                    counts["already_plaintext"] += 1
                    continue

                encrypted = data.get(LEGACY_COLUMN)
                if not isinstance(encrypted, str) or not encrypted:
                    counts["missing"] += 1
                    self.stderr.write(self.style.WARNING(
                        f"Row {row.id}: no civil_id or legacy encrypted value."
                    ))
                    continue

                try:
                    civil_id = self._decrypt(encrypted)
                except (InvalidToken, UnicodeError, ValueError):
                    counts["failed"] += 1
                    self.stderr.write(self.style.ERROR(
                        f"Row {row.id}: could not decrypt the legacy value."
                    ))
                    continue

                if dry_run:
                    counts["migrated"] += 1
                    continue

                try:
                    tables.update_row(
                        settings.APPWRITE_DATABASE_ID,
                        settings.APPWRITE_TABLE_ID,
                        row.id,
                        data={CIVIL_ID_COLUMN: civil_id},
                    )
                except AppwriteException as exc:
                    counts["failed"] += 1
                    self.stderr.write(self.style.ERROR(
                        f"Row {row.id}: update failed ({type(exc).__name__})."
                    ))
                    continue

                counts["migrated"] += 1

            cursor = page.rows[-1].id
            if len(page.rows) < PAGE_SIZE:
                break

        return counts

    def _decrypt(self, token):
        if self.fernet is None:
            key = settings.APPWRITE_ID_ENCRYPTION_KEY
            if not key:
                raise CommandError(
                    "APPWRITE_ID_ENCRYPTION_KEY is required while legacy encrypted "
                    "rows remain in the table."
                )
            try:
                self.fernet = Fernet(key)
            except ValueError as exc:
                raise CommandError("APPWRITE_ID_ENCRYPTION_KEY is not a valid Fernet key.") from exc

        plaintext = self.fernet.decrypt(token.encode("ascii")).decode("ascii")
        civil_id = normalize_civil_id(plaintext)
        if civil_id is None:
            raise ValueError("Decrypted value is not a 12-digit Civil ID.")
        return civil_id

    def _report(self, counts, dry_run):
        prefix = "Dry run: would migrate" if dry_run else "Migrated"
        self.stdout.write(
            f"Scanned {counts['rows']} rows. {prefix} {counts['migrated']}; "
            f"{counts['already_plaintext']} already plaintext; "
            f"{counts['missing']} missing both values; {counts['failed']} failed."
        )

    def _drop_legacy(self, tables):
        if self._find_column(tables, LEGACY_COLUMN) is None:
            self.stdout.write("The legacy encrypted column is already absent.")
            return

        tables.delete_column(
            settings.APPWRITE_DATABASE_ID,
            settings.APPWRITE_TABLE_ID,
            LEGACY_COLUMN,
        )
        self._wait_for_column(tables, LEGACY_COLUMN, present=False)
        self.stdout.write(self.style.SUCCESS(
            "Deleted the legacy civil_id_encrypted column."
        ))

    def _find_column(self, tables, key):
        columns = tables.list_columns(
            settings.APPWRITE_DATABASE_ID,
            settings.APPWRITE_TABLE_ID,
        ).columns
        return next((column for column in columns if getattr(column, "key", None) == key), None)

    def _wait_for_column(self, tables, key, present):
        deadline = time.monotonic() + COLUMN_TIMEOUT_SECONDS
        while True:
            column = self._find_column(tables, key)
            if present:
                if column is not None:
                    status = self._column_status(column)
                    if status == ColumnStatus.AVAILABLE.value:
                        return column
                    if status == ColumnStatus.FAILED.value:
                        raise CommandError(
                            f"Appwrite could not create the {key} column: {column.error}"
                        )
            elif column is None:
                return None

            if time.monotonic() >= deadline:
                state = "create" if present else "remove"
                raise CommandError(f"Timed out waiting for Appwrite to {state} the {key} column.")
            time.sleep(1)

    @staticmethod
    def _column_status(column):
        return getattr(column.status, "value", column.status)
