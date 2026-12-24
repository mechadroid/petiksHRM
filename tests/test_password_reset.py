import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import Client as Browser

from core.access import services as access
from core.access.models import PasswordReset, Role
from core.accounts.models import User

from .test_access import PASSWORD, people, sign_in  # noqa: F401  (people is a fixture)

pytestmark = pytest.mark.django_db(transaction=True)
NEW = "brand-new-passphrase-77"


def current(user):
    return User.objects.get(pk=user.pk)


def test_tenant_admin_cannot_set_an_hr_password_directly(people):
    target = people["hradmin"]
    browser = sign_in("tadmin")
    response = browser.post(f"/admin/accounts/user/{target.pk}/password/",
                            {"password1": NEW, "password2": NEW, "usable_password": "true"})
    assert response.status_code == 302
    connection.set_schema("acme")
    assert current(target).check_password(PASSWORD)


def test_revoking_the_role_does_not_open_a_way_round(people):
    grant = access.request_grant(by=people["tadmin"], user=people["third"], role=Role.CONFIRMER)
    access.decide_grant(by=people["hradmin"], grant=grant, approve=True)
    access.revoke_grant(by=people["tadmin"], grant=grant)
    assert access.is_hr_account(people["third"])


def test_reset_needs_a_second_person_then_forces_a_change(people):
    tadmin, hradmin, third = people["tadmin"], people["hradmin"], people["third"]
    grant = access.request_grant(by=tadmin, user=third, role=Role.HR_ADMIN)
    access.decide_grant(by=hradmin, grant=grant, approve=True)
    reset = access.request_password_reset(by=tadmin, user=third)
    for wrong in (tadmin, third):
        with pytest.raises((PermissionDenied, ValidationError)):
            access.decide_password_reset(by=wrong, reset=reset, approve=True)

    confirmer = sign_in("hradmin")
    page = confirmer.post("/admin/access/passwordreset/",
                          {"action": "confirm", "_selected_action": [reset.pk]})
    assert page.status_code == 200 and "no-store" in page["Cache-Control"]
    temporary = page.content.decode().split("third: ")[1].split()[0]

    owner = Browser(HTTP_HOST="acme.localhost")
    owner.post("/admin/login/?next=/admin/", {"username": "third", "password": temporary})
    blocked = owner.get("/admin/organization/employee/")
    assert blocked.status_code == 302 and blocked.url == "/admin/password_change/"

    same = {"old_password": temporary, "new_password1": temporary, "new_password2": temporary}
    owner.post("/admin/password_change/", same)
    assert owner.get("/admin/").status_code == 302  # keeping the temporary one is not enough

    owner.post("/admin/password_change/",
               {"old_password": temporary, "new_password1": NEW, "new_password2": NEW})
    assert owner.get("/admin/organization/employee/").status_code == 200
    connection.set_schema("acme")
    assert PasswordReset.objects.get().status == "done"


def test_ordinary_accounts_are_reset_directly_but_must_change(people):
    plain = people["officer"]
    with pytest.raises(ValidationError):
        access.request_password_reset(by=people["tadmin"], user=plain)
    browser = sign_in("tadmin")
    browser.post(f"/admin/accounts/user/{plain.pk}/password/",
                 {"password1": NEW, "password2": NEW, "usable_password": "true"})
    connection.set_schema("acme")
    assert current(plain).check_password(NEW) and current(plain).must_change_password
