"""Consistent, non-leaky error responses for the whole API.

Every error is returned as::

    {"error": {"status": 404, "code": "not_found", "message": "...", "details": {...}}}

Unexpected exceptions are logged server-side with a reference id and the
client only receives that id - never a traceback, SQL, or model internals.
"""
import logging
import uuid

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger("lep.api")
audit_log = logging.getLogger("lep.audit")


def _message_for(exc: exceptions.APIException) -> str:
    detail = exc.detail
    if isinstance(detail, str):
        return detail
    if isinstance(exc, exceptions.ValidationError):
        return "The request contained invalid data."
    return str(exc.default_detail)


def api_exception_handler(exc, context):
    if isinstance(exc, DjangoValidationError):
        exc = exceptions.ValidationError(
            exc.message_dict if hasattr(exc, "error_dict") else {"non_field_errors": exc.messages}
        )
    elif isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = exception_handler(exc, context)

    if response is None:
        # Unhandled -> 500 with an opaque reference for support/log correlation.
        ref = uuid.uuid4().hex[:12]
        logger.exception("Unhandled API error ref=%s view=%s", ref, context.get("view").__class__.__name__)
        return Response(
            {
                "error": {
                    "status": 500,
                    "code": "server_error",
                    "message": "An unexpected error occurred.",
                    "reference": ref,
                }
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    if response.status_code in (401, 403):
        request = context.get("request")
        audit_log.warning(
            "access_denied status=%s user=%s path=%s ip=%s",
            response.status_code,
            getattr(getattr(request, "user", None), "pk", None),
            getattr(request, "path", "?"),
            request.META.get("REMOTE_ADDR") if request is not None else None,
        )

    body = {
        "status": response.status_code,
        "code": exc.get_codes() if isinstance(exc.get_codes(), str) else getattr(exc, "default_code", "error"),
        "message": _message_for(exc),
    }
    if isinstance(exc, exceptions.ValidationError):
        body["code"] = "validation_error"
        body["details"] = exc.detail
    if isinstance(exc, exceptions.Throttled) and exc.wait is not None:
        body["retry_after_seconds"] = int(exc.wait)

    response.data = {"error": body}
    return response


class Conflict(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "The request conflicts with the current state of the resource."
    default_code = "conflict"
