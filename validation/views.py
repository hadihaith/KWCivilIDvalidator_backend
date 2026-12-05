import json

from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_safe

from .checksum import checksum_result, normalize_civil_id
from .statistics import record_validation


@require_safe
def health(request):
    return JsonResponse({"status": "ok"})


@csrf_exempt
@never_cache
@sensitive_variables("payload", "civil_id")
def validate(request):
    # This JSON endpoint has no session or cookie-based authentication.
    if request.method != "POST":
        return JsonResponse(
            {"error": "Use POST for Civil ID validation."},
            status=405,
            headers={"Allow": "POST"},
        )

    if request.content_type != "application/json":
        return JsonResponse({"error": "Send a JSON request body."}, status=415)

    try:
        payload = json.loads(request.body)
    except RequestDataTooBig:
        return JsonResponse({"error": "Request body exceeds 4 KiB."}, status=413)
    except (ValueError, RecursionError):
        return JsonResponse({"error": "Request body must contain valid JSON."}, status=400)

    civil_id = normalize_civil_id(payload.get("civil_id")) if isinstance(payload, dict) else None
    if civil_id is None:
        return JsonResponse({"error": "Send civil_id as a string containing 12 digits."}, status=400)

    result = checksum_result(civil_id)
    result["statistics"] = record_validation(civil_id, result["checksum_matches"])
    return JsonResponse(result)
