"""Shared by every module's API."""
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler as default_handler


def exception_handler(exc, context):
    """Services raise Django errors. Turn them into readable API answers."""
    if isinstance(exc, ValidationError):
        return Response({"detail": " ".join(exc.messages)}, status=400)
    if isinstance(exc, ObjectDoesNotExist):
        return Response({"detail": "Not found."}, status=404)
    if isinstance(exc, PermissionDenied):
        return Response({"detail": str(exc) or "You are not allowed to do that."}, status=403)
    return default_handler(exc, context)


def person_name(employee):
    return " ".join(filter(None, [employee.first_name, employee.last_name, employee.suffix]))


def user_name(user):
    if user is None:
        return "System"
    employee = getattr(user, "employee", None)
    return person_name(employee) if employee else user.login_id
