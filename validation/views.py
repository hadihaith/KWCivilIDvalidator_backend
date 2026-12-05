import json

from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_safe

from .birth_date import encoded_birth_date_error, parse_birth_date
from .checksum import checksum_result, normalize_civil_id
from .reverse_lookup import possible_civil_ids
from .statistics import record_validation


@require_safe
def health(request):
    return JsonResponse({"status": "ok"})


def read_json_post(request, method_error):
    if request.method != "POST":
        return JsonResponse(
            {"error": method_error},
            status=405,
            headers={"Allow": "POST"},
        )

    if request.content_type != "application/json":
        return JsonResponse({"error": "Send a JSON request body."}, status=415)

    try:
        return json.loads(request.body)
    except RequestDataTooBig:
        return JsonResponse({"error": "Request body exceeds 4 KiB."}, status=413)
    except (ValueError, RecursionError):
        return JsonResponse({"error": "Request body must contain valid JSON."}, status=400)


# Both JSON endpoints are anonymous and use no session or cookie-based authentication.
@csrf_exempt
@never_cache
@sensitive_variables("payload", "civil_id")
def validate(request):
    payload = read_json_post(request, "Use POST for Civil ID validation.")
    if isinstance(payload, JsonResponse):
        return payload

    civil_id = normalize_civil_id(payload.get("civil_id")) if isinstance(payload, dict) else None
    if civil_id is None:
        return JsonResponse({"error": "Send civil_id as a string containing 12 digits."}, status=400)

    result = checksum_result(civil_id)
    birth_date_error = encoded_birth_date_error(civil_id)
    valid = birth_date_error is None and result["checksum_matches"]
    result["birth_date_error"] = birth_date_error
    result["valid"] = valid
    result["statistics"] = record_validation(civil_id, valid)
    return JsonResponse(result)


@csrf_exempt
@never_cache
@sensitive_variables("payload", "birth_date")
def reverse_lookup(request):
    payload = read_json_post(request, "Use POST for reverse lookup.")
    if isinstance(payload, JsonResponse):
        return payload

    birth_date = parse_birth_date(payload.get("birth_date")) if isinstance(payload, dict) else None
    if birth_date is None:
        return JsonResponse({
            "error": "Send birth_date in YYYY-MM-DD format, from 1900-01-01 through today in Kuwait.",
        }, status=400)

    return JsonResponse(possible_civil_ids(birth_date))
