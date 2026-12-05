from django.urls import path

from validation.views import health, validate


urlpatterns = [
    path("health/", health, name="health"),
    path("api/v1/validate/", validate, name="validate"),
]
