import os
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent
IS_VERCEL_DEPLOYMENT = os.getenv("VERCEL_ENV") in {"production", "preview"}
if not IS_VERCEL_DEPLOYMENT:
    load_dotenv(BASE_DIR / ".env")

DEBUG = os.getenv("DJANGO_DEBUG") == "1" and not IS_VERCEL_DEPLOYMENT
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or (
    "django-insecure-local-development-only" if DEBUG else ""
)
if not SECRET_KEY:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY for production.")


def env_list(name, default=""):
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1" if DEBUG else "")
for variable in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
    host = os.getenv(variable, "").strip()
    if host and host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(host)

if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("Enable Vercel system variables or set DJANGO_ALLOWED_HOSTS.")

INSTALLED_APPS = ["corsheaders", "validation"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
APPEND_SLASH = False
DATA_UPLOAD_MAX_MEMORY_SIZE = 4096

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS")
CORS_URLS_REGEX = r"^/api/v1/validate/$"
CORS_ALLOW_METHODS = ("POST", "OPTIONS")
CORS_ALLOW_HEADERS = ("content-type",)

APPWRITE_ENDPOINT = os.getenv("APPWRITE_ENDPOINT", "").strip().rstrip("/")
APPWRITE_PROJECT_ID = os.getenv("APPWRITE_PROJECT_ID", "").strip()
APPWRITE_API_KEY = os.getenv("APPWRITE_API_KEY", "").strip()
APPWRITE_DATABASE_ID = os.getenv("APPWRITE_DATABASE_ID", "").strip()
APPWRITE_TABLE_ID = os.getenv("APPWRITE_TABLE_ID", "").strip()
APPWRITE_FINGERPRINT_SECRET = os.getenv("APPWRITE_FINGERPRINT_SECRET", "")

statistics_settings = {
    "APPWRITE_API_KEY": APPWRITE_API_KEY,
    "APPWRITE_DATABASE_ID": APPWRITE_DATABASE_ID,
    "APPWRITE_TABLE_ID": APPWRITE_TABLE_ID,
    "APPWRITE_FINGERPRINT_SECRET": APPWRITE_FINGERPRINT_SECRET,
}
APPWRITE_STATISTICS_ENABLED = any(statistics_settings.values())

if APPWRITE_STATISTICS_ENABLED:
    required = {
        **statistics_settings,
        "APPWRITE_ENDPOINT": APPWRITE_ENDPOINT,
        "APPWRITE_PROJECT_ID": APPWRITE_PROJECT_ID,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise ImproperlyConfigured("Missing Appwrite settings: " + ", ".join(missing))

    endpoint = urlsplit(APPWRITE_ENDPOINT)
    if endpoint.scheme != "https" or not endpoint.hostname:
        raise ImproperlyConfigured("APPWRITE_ENDPOINT must use HTTPS.")
    if len(APPWRITE_FINGERPRINT_SECRET) < 32:
        raise ImproperlyConfigured("APPWRITE_FINGERPRINT_SECRET must be at least 32 characters.")
