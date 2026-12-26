"""Sign in with a session cookie. Every change needs the CSRF token."""
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from core.approvals import services as approvals

from .utils import person_name


class LoginThrottle(SimpleRateThrottle):
    """Slows password guessing, per address and login ID."""

    scope = "login"
    rate = "10/min"

    def get_cache_key(self, request, view):
        login_id = str(request.data.get("login_id", "")).strip().lower()[:150]
        return f"login:{self.get_ident(request)}:{login_id}"


class Credentials(serializers.Serializer):
    login_id = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, trim_whitespace=False)


class PasswordChange(serializers.Serializer):
    old_password = serializers.CharField(max_length=128, trim_whitespace=False)
    new_password = serializers.CharField(max_length=128, trim_whitespace=False)


def _profile(request):
    user = request.user
    employee = getattr(user, "employee", None)
    return {
        "login_id": user.login_id,
        "name": person_name(employee) if employee else user.login_id,
        "client": request.tenant.name,
        "is_employee": employee is not None,
        "must_change_password": user.must_change_password,
        "pending_approvals": approvals.waiting_for(user).count(),
    }


@method_decorator(ensure_csrf_cookie, name="dispatch")
class Csrf(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        return Response({})


@method_decorator(csrf_protect, name="dispatch")  # DRF skips CSRF for anonymous users
class Login(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [LoginThrottle]

    def post(self, request):
        data = Credentials(data=request.data)
        data.is_valid(raise_exception=True)
        user = authenticate(request, username=data.validated_data["login_id"].strip(),
                            password=data.validated_data["password"])
        if user is None:
            return Response({"detail": "Wrong login ID or password."}, status=400)
        login(request, user)
        return Response(_profile(request))


class Logout(APIView):
    def post(self, request):
        logout(request)
        return Response(status=204)


class Me(APIView):
    def get(self, request):
        return Response(_profile(request))


class Password(APIView):
    def post(self, request):
        data = PasswordChange(data=request.data)
        data.is_valid(raise_exception=True)
        old, new = data.validated_data["old_password"], data.validated_data["new_password"]
        user = request.user
        if not user.check_password(old):
            raise ValidationError("The current password is wrong.")
        if old == new:
            raise ValidationError("Choose a different password.")
        validate_password(new, user)
        user.set_password(new)
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])
        update_session_auth_hash(request, user)
        return Response(_profile(request))
