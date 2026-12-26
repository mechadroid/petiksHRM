from django.urls import path

from . import api

urlpatterns = [
    path("types", api.Types.as_view()),
    path("requests", api.Requests.as_view()),
    path("requests/<int:pk>/cancel", api.Cancel.as_view()),
    path("requests/<int:pk>/resubmit", api.Resubmit.as_view()),
    path("requests/<int:pk>/request-cancellation", api.RequestCancellation.as_view()),
    path("requests/<int:pk>/withdraw-cancellation", api.WithdrawCancellation.as_view()),
    path("requests/<int:pk>/appeal", api.Appeal.as_view()),
]
