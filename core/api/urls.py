from django.urls import path

from . import approvals, auth

urlpatterns = [
    path("auth/csrf", auth.Csrf.as_view()),
    path("auth/login", auth.Login.as_view()),
    path("auth/logout", auth.Logout.as_view()),
    path("auth/me", auth.Me.as_view()),
    path("auth/password", auth.Password.as_view()),
    path("approvals/inbox", approvals.Inbox.as_view()),
    path("approvals/<uuid:pk>/decide", approvals.Decide.as_view()),
]
