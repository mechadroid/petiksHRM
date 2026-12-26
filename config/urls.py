"""Client sites only. The platform site (urls_public) has no API."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("core.api.urls")),
    path("api/leave/", include("modules.leave.urls")),
]
