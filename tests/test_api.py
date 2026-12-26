import datetime as dt

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client as Browser
from django_tenants.utils import schema_context

from core.accounts.models import User
from modules.leave import models as lm

from .test_access import PASSWORD, people  # noqa: F401
from .test_approvals import team  # noqa: F401
from .test_leave import setup  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def clear_throttle():
    cache.clear()


class Api:
    """A browser that behaves like the app: cookie session plus CSRF header."""

    def __init__(self, host="acme.localhost"):
        self.browser = Browser(HTTP_HOST=host, enforce_csrf_checks=True)
        self.browser.get("/api/auth/csrf")

    def get(self, path):
        return self.browser.get(path)

    def post(self, path, data=None, csrf=True):
        cookie = self.browser.cookies.get("csrftoken")
        headers = {"HTTP_X_CSRFTOKEN": cookie.value} if csrf and cookie else {}
        return self.browser.post(path, data or {}, content_type="application/json", **headers)

    def sign_in(self, name, password=PASSWORD):
        return self.post("/api/auth/login", {"login_id": name, "password": password})


def api(name):
    client = Api()
    assert client.sign_in(name).status_code == 200
    return client


def dates(setup, first=0, last=0, **extra):  # noqa: F811
    return {"start": str(setup["mon"] + dt.timedelta(days=first)),
            "end": str(setup["mon"] + dt.timedelta(days=last)), **extra}


def new(setup, first=0, last=0, **extra):  # noqa: F811
    return dict(dates(setup, first, last, **extra), type=setup["kind"].pk)


def test_login_needs_csrf_and_the_right_password(setup):  # noqa: F811
    client = Api()
    body = {"login_id": "staff", "password": PASSWORD}
    assert client.post("/api/auth/login", body, csrf=False).status_code == 403
    assert client.sign_in("staff", "wrong").status_code == 400
    assert client.get("/api/auth/me").status_code == 403
    assert client.sign_in("STAFF").status_code == 200
    assert client.get("/api/auth/me").json()["login_id"] == "staff"
    assert client.post("/api/leave/requests", new(setup), csrf=False).status_code == 403
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/me").status_code == 403


def test_password_guessing_is_slowed(setup):  # noqa: F811
    client = Api()
    codes = [client.sign_in("staff", "wrong").status_code for _ in range(12)]
    assert codes[-1] == 429


def test_temporary_password_blocks_the_api_until_changed(setup):  # noqa: F811
    with schema_context("acme"):
        User.objects.filter(login_id="staff").update(must_change_password=True)
    client = api("staff")
    blocked = client.get("/api/leave/types")
    assert blocked.status_code == 403 and blocked.json()["code"] == "password_change_required"
    assert client.get("/api/approvals/inbox").status_code == 403
    same = {"old_password": PASSWORD, "new_password": PASSWORD}
    assert client.post("/api/auth/password", same).status_code == 400
    weak = {"old_password": PASSWORD, "new_password": "123"}
    assert client.post("/api/auth/password", weak).status_code == 400
    good = {"old_password": PASSWORD, "new_password": "another-long-password-77"}
    assert client.post("/api/auth/password", good).status_code == 200
    assert client.get("/api/leave/types").status_code == 200


def test_file_track_and_approve(setup):  # noqa: F811
    staff, boss = api("staff"), api("boss")
    vacation = next(t for t in staff.get("/api/leave/types").json() if t["id"] == setup["kind"].pk)
    assert {b["year"]: float(b["available"]) for b in vacation["balances"]}[setup["year"]] == 3
    filed = staff.post("/api/leave/requests", new(setup, 0, 1, reason="Trip"))
    assert filed.status_code == 201 and filed.json()["waiting_on"] == ["boss Cruz"]
    assert boss.get("/api/auth/me").json()["pending_approvals"] == 1
    [task] = boss.get("/api/approvals/inbox").json()
    assert task["title"] == "Vacation Leave" and task["reason"] == "Trip" and float(task["days"]) == 2
    url = f"/api/approvals/{task['id']}/decide"
    assert staff.post(url, {"decision": "approve"}).status_code == 403  # own request
    assert boss.post(url, {"decision": "reject"}).status_code == 400  # needs a reason
    assert boss.post(url, {"decision": "approve"}).status_code == 204
    hr = api("hradmin")
    assert hr.post(url, {"decision": "approve"}).status_code == 204
    [item] = staff.get("/api/leave/requests").json()
    assert item["status"] == "approved" and item["can_request_cancel"]
    assert [h["action"] for h in item["history"]] == ["submitted", "approve", "approve"]

    ask = f"/api/leave/requests/{item['id']}/request-cancellation"
    assert staff.post(ask, {"reason": "Plans changed"}).status_code == 204
    [task] = boss.get("/api/approvals/inbox").json()
    assert task["type"] == "leave_cancel" and task["title"].startswith("Cancel approved")
    assert boss.post(f"/api/approvals/{task['id']}/decide", {"decision": "return", "reason": "?"}).status_code == 204
    withdraw = f"/api/leave/requests/{item['id']}/withdraw-cancellation"
    assert staff.post(withdraw).status_code == 204
    [item] = staff.get("/api/leave/requests").json()
    assert item["status"] == "approved" and item["cancellation"]["status"] == "cancelled"


def test_return_resubmit_reject_appeal_cancel(setup):  # noqa: F811
    staff, boss = api("staff"), api("boss")
    pk = staff.post("/api/leave/requests", new(setup, 0, 1)).json()["id"]

    def decide(decision, reason):
        [task] = boss.get("/api/approvals/inbox").json()
        assert boss.post(f"/api/approvals/{task['id']}/decide",
                         {"decision": decision, "reason": reason}).status_code == 204

    decide("return", "One day only")
    half = dates(setup, 0, 0)
    half["half_days"] = [half["start"]]
    assert staff.post(f"/api/leave/requests/{pk}/resubmit", half).status_code == 204
    decide("reject", "Short staffed")
    [item] = staff.get("/api/leave/requests").json()
    assert item["status"] == "rejected" and item["can_appeal"] and float(item["days"]) == 0.5
    assert staff.post(f"/api/leave/requests/{pk}/appeal", {"reason": "Please"}).status_code == 204
    assert staff.get("/api/leave/requests").json()[0]["appeal_waiting"]
    other = staff.post("/api/leave/requests", new(setup, 2, 2)).json()["id"]
    assert staff.post(f"/api/leave/requests/{other}/cancel").status_code == 204


def test_nobody_reaches_another_persons_leave(setup):  # noqa: F811
    staff, boss = api("staff"), api("boss")
    pk = staff.post("/api/leave/requests", new(setup)).json()["id"]
    assert boss.get("/api/leave/requests").json() == []
    assert boss.post(f"/api/leave/requests/{pk}/cancel").status_code == 404
    outsider = api("officer")  # a login with no employee record
    assert outsider.get("/api/leave/types").status_code == 403
    assert outsider.post("/api/leave/requests", new(setup)).status_code == 403
    assert lm.LeaveRequest.objects.get(pk=pk).status == "pending"


def test_a_session_works_on_its_own_client_only(setup):  # noqa: F811
    staff = api("staff")
    other = Browser(HTTP_HOST="beta.localhost")
    other.cookies["sessionid"] = staff.browser.cookies["sessionid"].value
    assert other.get("/api/auth/me").status_code == 403
    assert Browser(HTTP_HOST="localhost").get("/api/auth/me").status_code == 404


def test_demo_data_gives_working_logins(people, settings, capsys):  # noqa: F811
    settings.DEBUG = True
    call_command("seed_demo", schema="acme")
    lines = [ln.split() for ln in capsys.readouterr().out.splitlines() if ln.startswith("  demo.")]
    passwords = {name: password for name, password in lines}
    staff = Api()
    assert staff.sign_in("demo.staff", passwords["demo.staff"]).status_code == 200
    assert len(staff.get("/api/leave/types").json()) >= 1
    call_command("seed_demo", schema="acme")  # safe to repeat
