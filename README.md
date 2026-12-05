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

The API checks the encoded birth date and checksum independently of storage. Saving numbers that pass both checks requires all Appwrite settings. Local management commands and WSGI load the repository's `.env`. Vercel deployments use project environment variables.

## API

Send a JSON POST to `/api/v1/validate/` with a `civil_id` string. Keep any leading zeroes. The API accepts Western, Arabic-Indic, and Eastern Arabic-Indic digits, spaces, and hyphens.

```sh
curl http://127.0.0.1:8000/api/v1/validate/ \
  -H 'Content-Type: application/json' \
  --data '{"civil_id":"222222222227"}'
```

This example matches the checksum and fails validation because the month is 22.

```json
{
  "checksum_matches": true,
  "weighted_sum": 114,
  "remainder": 4,
  "expected_check_digit": 7,
  "entered_check_digit": 7,
  "birth_date_error": "invalid_calendar_date",
  "valid": false,
  "statistics": "skipped"
}
```

`valid` indicates that the checksum and encoded birth date both pass. A birth date uses century digit `2` for 1900–1999 or `3` for 2000–2099, followed by a calendar-valid `YYMMDD` on or before today in Kuwait. `birth_date_error` is `null` for a valid date and otherwise reports `unsupported_century`, `invalid_calendar_date`, or `future_date`.

Well-formed inputs return HTTP 200 for either validation outcome. When the computed check digit would be 10 or 11, `expected_check_digit` is `null` and the checksum fails. Format or JSON errors return 400, the wrong HTTP method returns 405, a body over 4 KiB returns 413, and an unsupported content type returns 415.

### Reverse lookup

Send a JSON POST to `/api/v1/reverse/` with a `birth_date` string in `YYYY-MM-DD` format. Dates are supported from January 1, 1900 through today in Kuwait, within the 20th and 21st century encodings.

```sh
curl http://127.0.0.1:8000/api/v1/reverse/ \
  -H 'Content-Type: application/json' \
  --data '{"birth_date":"2005-06-04"}'
```

The response has a seven-digit `prefix` (in this case `3050604`) and a `candidates` array. The first digit is `2` for 1900–1999 and `3` for 2000–2099, followed by the two-digit year, month, and day. The API tries every four-digit serial from `0000` to `9999` and adds the computed check digit when it fits in one digit. Candidates are 12-digit strings sorted by serial. Official records are required to confirm issuance. Reverse lookup computes the results without querying or writing to Appwrite.

`GET /health/` checks that Django is serving requests. Both API routes accept anonymous requests and use no browser cookies. `CORS_ALLOWED_ORIGINS` tells browsers which Astro origins can read API responses. Restricting who can submit validations requires authentication in Django.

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

A Civil ID that passes both checks is stored as the normalized 12-digit value in `civil_id`. A keyed SHA-256 fingerprint identifies the number and provides a stable row ID, and repeated checks update the same row. A successful save returns `statistics: "recorded"`. A checksum mismatch or a rejected birth date returns `statistics: "skipped"` and creates no row. `disabled` means storage settings are incomplete. `unconfirmed` means the validator could not confirm a write, which can happen after a timeout.

The old `civil_id_encrypted` column is no longer read or written. Delete it in the Appwrite Console if it is still present.

> **Sensitive data:** `civil_id` is stored in plaintext. A leaked Appwrite API key, project export, or backup exposes real government identifiers. Keep the table permissionless, grant the API key only the scopes it needs, rotate keys, limit retention, and avoid exporting production rows. Appwrite backups and logs may retain values.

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

   You can add the Appwrite settings as you create the database and table. The checksum API is available while setup is incomplete, and statistics start once all six runtime Appwrite variables are set and the project is redeployed.

4. After deploying, open `https://YOUR_API_HOST/health/` and check that it returns `{"status":"ok"}`. Verify storage in a test environment using synthetic values. A live matching request creates a plaintext row in the production table.

Keep `DJANGO_SECRET_KEY`, `APPWRITE_API_KEY`, and `APPWRITE_FINGERPRINT_SECRET` in Vercel's backend project settings. The Astro site needs the backend URL for its API integration. Django runs the checksum and holds the storage credentials. Appwrite stores the records in a private table. This backend uses no local database; create the Appwrite columns in the Console before deploying.

[Vercel Django deployment](https://vercel.com/docs/frameworks/full-stack/django) · [Vercel system environment variables](https://vercel.com/docs/environment-variables/system-environment-variables)
