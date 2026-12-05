# Kuwait Civil ID Validator API

A Django 5.2 backend for the [Astro frontend](https://github.com/hadihaith/KWCivilIDvalidator), built for Python 3.13 and Vercel. The Astro frontend targets GitHub Pages. It implements the [Kuwait Civil ID checksum](https://github.com/prakhar1989/hugo-blog/blob/master/content/articles/kuwait-civil-id-checksum.markdown). A checksum match indicates that the digits follow the rule. Confirming issuance requires an official record.

## Run locally

```sh
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python manage.py test
python manage.py runserver
```

The API checks checksums independently of storage. Saving matching numbers requires all Appwrite settings. Local management commands and WSGI load the repository's `.env`. Vercel deployments use project environment variables.

## API

Send a JSON POST to `/api/v1/validate/` with a `civil_id` string. Keep any leading zeroes. The API accepts Western, Arabic-Indic, and Eastern Arabic-Indic digits, spaces, and hyphens.

```sh
curl http://127.0.0.1:8000/api/v1/validate/ \
  -H 'Content-Type: application/json' \
  --data '{"civil_id":"000000000027"}'
```

Example response for this synthetic input:

```json
{
  "checksum_matches": true,
  "weighted_sum": 4,
  "remainder": 4,
  "expected_check_digit": 7,
  "entered_check_digit": 7,
  "statistics": "disabled"
}
```

Well-formed inputs return HTTP 200 for either checksum outcome. When the computed check digit would be 10 or 11, `expected_check_digit` is `null` and the checksum fails. Format or JSON errors return 400, the wrong HTTP method returns 405, a body over 4 KiB returns 413, and an unsupported content type returns 415.

`GET /health/` checks that Django is serving requests. The validation API accepts anonymous requests and uses no browser cookies. `CORS_ALLOWED_ORIGINS` tells browsers which Astro origins can read API responses. Restricting who can submit validations requires authentication in Django.

## Private Appwrite storage

The endpoint and project ID are already in `.env.example`. In that Appwrite project:

1. Use the private `possible_civil_ids` TablesDB table in the `civilid` database. Leave table and row permissions empty so storage is server-only.
2. Add the following required columns.

   | Column | Type |
   | --- | --- |
   | `id_fingerprint` | Varchar, size 64 |
   | `civil_id` | Varchar, size 12 |

3. Create a server API key with the `rows.write` scope. Add the key and the actual database and table IDs to `.env` as `APPWRITE_API_KEY`, `APPWRITE_DATABASE_ID`, and `APPWRITE_TABLE_ID`.
4. Generate a separate secret with `python -c 'import secrets; print(secrets.token_hex(32))'` and set it as `APPWRITE_FINGERPRINT_SECRET`. Keep this secret stable so repeated numbers group together over time. Store these values only in the server environment or its private `.env`.

A matching Civil ID is stored as the normalized 12-digit value in `civil_id`. A keyed SHA-256 fingerprint identifies the number and provides a stable row ID, and repeated checks update the same row. A successful save returns `statistics: "recorded"`. A mismatch returns `statistics: "skipped"` and creates no row. `disabled` means storage settings are incomplete. `unconfirmed` means the validator could not confirm a write, which can happen after a timeout.

> **Sensitive data:** `civil_id` is stored in plaintext. A leaked Appwrite API key, project export, or backup exposes real government identifiers. Keep the table permissionless, grant the API key only the scopes it needs, rotate keys, limit retention, and avoid exporting production rows. Appwrite backups and logs may retain values even after the legacy column is removed.

### Migrate existing encrypted rows

Earlier versions stored a Fernet ciphertext in `civil_id_encrypted`. The schema is owned by Appwrite and this backend has no local database, so the upgrade is a one-off Django management command rather than an ORM migration. Until the `civil_id` column exists, writes from this version report `unconfirmed`; old instances keep writing encrypted rows until they are replaced.

1. Temporarily set `APPWRITE_ID_ENCRYPTION_KEY` to the key used by the previous deployment. Create a temporary server API key with `columns.read`, `columns.write`, `rows.read`, and `rows.write`, use it for the migration, and delete it afterward. Runtime writes still need only `rows.write`.
2. Preview the changes:

   ```sh
   python manage.py migrate_civil_ids --dry-run
   ```

3. Backfill plaintext values. The command creates `civil_id` if it is missing, decrypts each legacy row, and updates the existing row ID in place. It does not print Civil IDs.

   ```sh
   python manage.py migrate_civil_ids
   ```

4. Deploy this backend version once the `civil_id` column exists, so new writes stop using `civil_id_encrypted`.
5. Spot-check migrated rows in the Appwrite Console.
6. After confirming that no older backend instance is still writing encrypted rows, remove the legacy ciphertext during a quiet window. This invocation rescans and backfills any remaining legacy rows before deleting the column:

   ```sh
   python manage.py migrate_civil_ids --drop-legacy
   ```

7. Remove `APPWRITE_ID_ENCRYPTION_KEY` from the environment and reduce the API key back to `rows.write`.

The command is idempotent and skips rows that already contain `civil_id`. `--drop-legacy` permanently deletes `civil_id_encrypted`; it refuses to run if any row failed or has neither value, and it requires the backfill to run in the same invocation. Keep the encryption key available until you no longer need the encrypted column or its backups.

### Run the migration from GitHub Actions

The manually triggered [Migrate Civil IDs workflow](.github/workflows/migrate-civil-ids.yml) runs the same command without keeping production credentials on a local machine.

1. In the repository settings, create an environment named `production`. Add required reviewers if you want an approval gate before migrations.
2. Add these environment or repository secrets:

   | Secret | Value |
   | --- | --- |
   | `APPWRITE_ENDPOINT` | The Appwrite API endpoint |
   | `APPWRITE_PROJECT_ID` | The Appwrite project ID |
   | `APPWRITE_API_KEY` | A temporary migration key with `columns.read`, `columns.write`, `rows.read`, and `rows.write` |
   | `APPWRITE_DATABASE_ID` | The Appwrite database ID |
   | `APPWRITE_TABLE_ID` | The private TablesDB table ID |
   | `APPWRITE_ID_ENCRYPTION_KEY` | The legacy Fernet key |

3. The workflow only appears under **Actions** after its file reaches the default branch, and the same push can trigger a Vercel deployment of the new write path. Before pushing, either add the `civil_id` column manually in Appwrite Console (`varchar`, size 12, not required, encryption off) or temporarily disable the Vercel production deployment. This avoids a window where the new backend writes to a missing column.
4. Open **Actions** → **Migrate Civil IDs** → **Run workflow**, choose `dry-run`, and inspect the report.
5. Run it again with `backfill`.
6. Confirm the updated backend is deployed and healthy. If you paused Vercel, deploy it now.
7. After confirming no older backend is writing encrypted rows, run the workflow with `drop-legacy` and type `drop-legacy` in the confirmation input.
8. Delete the temporary Appwrite API key and the migration secrets. Remove `APPWRITE_ID_ENCRYPTION_KEY` from the Vercel project.

The workflow sets `DJANGO_DEBUG=1` only so the standalone management command does not need the production Django secret; the Appwrite credentials still point at production. The command does not print Civil IDs, and GitHub masks the configured secrets in logs.

[Appwrite server authentication](https://appwrite.io/docs/apis/rest) · [TablesDB columns](https://appwrite.io/docs/products/databases/tablesdb/tables)

## Deploy the backend on Vercel

1. Import this repository as its own Vercel project with the repository root as the **Root Directory**. Vercel detects Django's WSGI application from `manage.py`. The checked-in configuration selects Python 3.13 and the Singapore function region (`sin1`), close to Appwrite.
2. Enable **System Environment Variables** in the Vercel project. Django uses those variables for the generated deployment, branch, and production hostnames. Add any additional backend domains as a comma-separated `DJANGO_ALLOWED_HOSTS` value without schemes or paths.
3. Set these variables in Vercel before deploying. For a preview deployment, configure its own Django secret and leave the Appwrite write credentials unset or use a separate Appwrite table.

   | Variable | Production value |
   | --- | --- |
   | `DJANGO_SECRET_KEY` | Generate a secret with `python -c 'import secrets; print(secrets.token_hex(32))'` |
   | `CORS_ALLOWED_ORIGINS` | The GitHub Pages origin, such as `https://hadihaith.github.io`. Use the custom domain if it serves the frontend, and omit repository paths and trailing slashes. |
   | `APPWRITE_ENDPOINT` | `https://sgp.cloud.appwrite.io/v1` |
   | `APPWRITE_PROJECT_ID` | `6b140f02002f2d5623d0` |
   | `APPWRITE_API_KEY` | The private Appwrite server key with `rows.write` |
   | `APPWRITE_DATABASE_ID` | The Appwrite database ID |
   | `APPWRITE_TABLE_ID` | The private TablesDB table ID |
   | `APPWRITE_FINGERPRINT_SECRET` | A separate random secret generated with the same command |
   | `APPWRITE_ID_ENCRYPTION_KEY` | Optional; only needed temporarily to migrate legacy encrypted rows |

   You can add the Appwrite settings as you create the database and table. The checksum API is available while setup is incomplete, and statistics start once all six runtime Appwrite variables are set and the project is redeployed.

4. After deploying, open `https://YOUR_API_HOST/health/` and check that it returns `{"status":"ok"}`. Verify storage in a test environment using synthetic values. A live matching request creates a plaintext row in the production table.

Keep `DJANGO_SECRET_KEY`, `APPWRITE_API_KEY`, and `APPWRITE_FINGERPRINT_SECRET` in Vercel's backend project settings. The Astro site needs the backend URL for its API integration. Django runs the checksum and holds the storage credentials. Appwrite stores the records in a private table. This backend uses no local database; Appwrite schema changes are applied with the management command described above.

[Vercel Django deployment](https://vercel.com/docs/frameworks/full-stack/django) · [Vercel system environment variables](https://vercel.com/docs/environment-variables/system-environment-variables)
