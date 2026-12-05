from django.urls import path

from validation.views import health, reverse_lookup, validate


urlpatterns = [
    path("health/", health, name="health"),
    path("api/v1/validate/", validate, name="validate"),
    path("api/v1/reverse/", reverse_lookup, name="reverse-lookup"),
]
