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

The API works with statistics disabled when the Appwrite credential, database, table, and fingerprint secret fields are all blank. Local management commands and WSGI load the repository's `.env`. Vercel deployments use project environment variables.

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

## Appwrite statistics

The endpoint and project ID are already in `.env.example`. In that Appwrite project:

1. Create a database and a private TablesDB table, such as `validation_events`. Leave public table and row permissions empty.
2. Add the following required columns.

   | Column | Type |
   | --- | --- |
   | `id_fingerprint` | Varchar, size 64 |
   | `checksum_matches` | Boolean |

3. Create a server API key with the `rows.write` scope. Add the key and the actual database and table IDs to `.env` as `APPWRITE_API_KEY`, `APPWRITE_DATABASE_ID`, and `APPWRITE_TABLE_ID`.
4. Generate a separate secret with `python -c 'import secrets; print(secrets.token_hex(32))'` and set it as `APPWRITE_FINGERPRINT_SECRET`. Keep this secret stable so repeated numbers group together over time. Store these values only in the server environment or its private `.env`.

Each 12-digit submission can create one Appwrite row with its checksum outcome, a keyed SHA-256 fingerprint of the normalized digits, and Appwrite's creation timestamp. When a write succeeds the API returns `statistics: "recorded"`. If the write cannot be confirmed, the API still returns the checksum verdict with `statistics: "unconfirmed"`. This response can occur after a timeout even if Appwrite received the row.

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

   To deploy with validation only, omit the Appwrite API key, database ID, table ID, and fingerprint secret together. The four values enable statistics when supplied together.

4. After deploying, open `https://YOUR_API_HOST/health/` and check that it returns `{"status":"ok"}`. Send the synthetic request from the API example to the deployed `/api/v1/validate/` route to check the checksum and the Appwrite write status.

Keep `DJANGO_SECRET_KEY`, `APPWRITE_API_KEY`, and `APPWRITE_FINGERPRINT_SECRET` in Vercel's backend project settings. The Astro site needs the backend URL for its API integration. Django runs the checksum and holds the storage credentials. Appwrite stores the statistics in a private table. This backend uses no local database or migration step.

[Vercel Django deployment](https://vercel.com/docs/frameworks/full-stack/django) · [Vercel system environment variables](https://vercel.com/docs/environment-variables/system-environment-variables)
