from appwrite.client import Client
from django.conf import settings


def get_appwrite_client() -> Client:
    """Create a server SDK client for the Appwrite project in Django settings."""
    return (
        Client()
        .set_endpoint(settings.APPWRITE_ENDPOINT)
        .set_project(settings.APPWRITE_PROJECT_ID)
        .set_key(settings.APPWRITE_API_KEY)
    )
