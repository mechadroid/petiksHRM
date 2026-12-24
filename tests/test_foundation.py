import pytest
from django.db import IntegrityError
from django.test import Client as Browser
from django_tenants.utils import schema_context

from core.accounts.models import User

pytestmark = pytest.mark.django_db(transaction=True)
PASSWORD = "a-long-test-password-42"


def test_same_login_id_is_separate_per_client(two_clients):
    with schema_context("acme"):
        first = User.objects.create_user("EMP-001", PASSWORD)
    with schema_context("beta"):
        assert not User.objects.filter(login_id="EMP-001").exists()
        second = User.objects.create_user("EMP-001", PASSWORD)
    assert first.pk != second.pk


def test_login_id_is_unique_ignoring_case(two_clients):
    with schema_context("acme"):
        User.objects.create_user("EMP-001", PASSWORD)
        assert User.objects.get_by_natural_key("emp-001").login_id == "EMP-001"
        with pytest.raises(IntegrityError):
            User.objects.create_user("emp-001", PASSWORD)


def test_blank_login_id_is_rejected(two_clients):
    with schema_context("acme"), pytest.raises(ValueError):
        User.objects.create_user("   ", PASSWORD)


def test_login_and_session_stay_with_their_client(two_clients):
    with schema_context("acme"):
        User.objects.create_superuser("admin", PASSWORD)

    acme = Browser(HTTP_HOST="acme.localhost")
    assert acme.login(username="admin", password=PASSWORD) is not None
    response = acme.post("/admin/login/?next=/admin/",
                         {"username": "admin", "password": PASSWORD})
    assert response.status_code == 302
    assert acme.get("/admin/").status_code == 200

    # The same cookie presented to another client is not a login there.
    beta = Browser(HTTP_HOST="beta.localhost")
    beta.cookies = acme.cookies
    assert beta.get("/admin/").status_code == 302
    failed = Browser(HTTP_HOST="beta.localhost").post(
        "/admin/login/", {"username": "admin", "password": PASSWORD})
    assert failed.status_code == 200  # form shown again: rejected


def test_client_superuser_cannot_see_platform_data(two_clients):
    with schema_context("acme"):
        User.objects.create_superuser("admin", PASSWORD)
    acme = Browser(HTTP_HOST="acme.localhost")
    acme.post("/admin/login/?next=/admin/", {"username": "admin", "password": PASSWORD})
    assert acme.get("/admin/tenants/client/").status_code == 403
    assert acme.get("/admin/tenants/domain/").status_code == 403
