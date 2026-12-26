from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse


# The only API calls open to someone who still has a temporary password.
API_ALLOWED = {"/api/auth/csrf", "/api/auth/login", "/api/auth/logout", "/api/auth/me",
               "/api/auth/password"}


class ForcePasswordChange:
    """Someone with a temporary password must replace it before doing anything else."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if not (user.is_authenticated and user.must_change_password):
            return self.get_response(request)
        if request.path.startswith("/api/"):
            if request.path not in API_ALLOWED:
                return JsonResponse({"detail": "Change your temporary password first.",
                                     "code": "password_change_required"}, status=403)
            return self.get_response(request)
        change = reverse("admin:password_change")
        allowed = {change, reverse("admin:password_change_done"), reverse("admin:logout")}
        if request.path.startswith("/admin/") and request.path not in allowed:
            return redirect(change)
        response = self.get_response(request)
        if (request.path == change and request.method == "POST" and response.status_code == 302
                and request.POST.get("new_password1") != request.POST.get("old_password")):
            user.must_change_password = False
            user.save(update_fields=["must_change_password"])
        return response
