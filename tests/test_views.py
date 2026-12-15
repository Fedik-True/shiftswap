from datetime import timedelta

import pytest
from django.core.management import call_command
from django.urls import reverse

from rota import services
from rota.models import Shift, SwapRequest


@pytest.fixture
def logged_in(client):
    def login(user):
        client.force_login(user)
        return client

    return login


def test_pages_need_login(client, db):
    response = client.get(reverse("rota:dashboard"))
    assert response.status_code == 302
    assert "/accounts/login/" in response["Location"]


def test_dashboard_lists_next_shifts(logged_in, anna, add_shift, base_day):
    add_shift(anna, base_day)
    response = logged_in(anna).get(reverse("rota:dashboard"))
    assert response.status_code == 200
    assert f"{base_day.day} {base_day:%b}" in response.content.decode()


def test_user_without_team_sees_explanation(client, django_user_model):
    user = django_user_model.objects.create_user("loner", password="pw-for-tests-123")
    client.force_login(user)
    response = client.get(reverse("rota:dashboard"))
    assert response.status_code == 403
    assert b"not in a team" in response.content


def test_offer_and_take_through_the_ui(logged_in, client, anna, boris, add_shift, base_day):
    shift = add_shift(anna, base_day)
    logged_in(anna).post(reverse("rota:offer", args=[shift.pk]), {"note": "doctor"})
    request = SwapRequest.objects.get(shift=shift)

    client.force_login(boris)
    board = client.get(reverse("rota:board"))
    assert b"doctor" in board.content
    page = client.get(reverse("rota:take", args=[request.pk]))
    assert b"Fits your schedule" in page.content
    client.post(reverse("rota:take", args=[request.pk]), {"return_shift": ""})
    request.refresh_from_db()
    assert request.status == SwapRequest.Status.PENDING


def test_take_page_shows_rule_problem(logged_in, anna, boris, add_shift, base_day):
    add_shift(boris, base_day - timedelta(days=1), "N")
    request = services.offer_shift(add_shift(anna, base_day, "D"), anna)
    response = logged_in(boris).get(reverse("rota:take", args=[request.pk]))
    assert b"0 h of rest" in response.content


def test_workers_cannot_open_lead_pages(logged_in, anna):
    client = logged_in(anna)
    assert client.get(reverse("rota:approvals")).status_code == 403
    assert client.get(reverse("rota:builder")).status_code == 403


def test_lead_approves_from_the_ui(logged_in, anna, boris, lead, add_shift, base_day):
    shift = add_shift(anna, base_day)
    request = services.offer_shift(shift, anna)
    services.take(request, boris)
    client = logged_in(lead)
    assert b"Rules check passed" in client.get(reverse("rota:approvals")).content
    client.post(reverse("rota:approve", args=[request.pk]))
    shift.refresh_from_db()
    assert shift.worker == boris


def test_rota_builder_creates_shifts(logged_in, lead, anna, base_day):
    response = logged_in(lead).post(
        reverse("rota:builder"),
        {
            "members": [anna.pk],
            "pattern": "DDNN----",
            "start": base_day.isoformat(),
            "days": 8,
            "stagger": 0,
            "offset": 0,
        },
    )
    assert response.status_code == 302
    assert Shift.objects.filter(worker=anna).count() == 4


def test_rota_builder_explains_unknown_code(logged_in, lead, anna, base_day):
    response = logged_in(lead).post(
        reverse("rota:builder"),
        {"members": [anna.pk], "pattern": "DDE-", "start": base_day.isoformat(), "days": 8, "stagger": 0, "offset": 0},
    )
    assert b"Unknown shift code E" in response.content


def test_other_team_cannot_see_request(logged_in, anna, add_shift, base_day, django_user_model):
    from rota.models import Membership, Team

    other_team = Team.objects.create(name="Other")
    outsider = django_user_model.objects.create_user("out", password="pw-for-tests-123")
    Membership.objects.create(user=outsider, team=other_team)
    request = services.offer_shift(add_shift(anna, base_day), anna)
    assert logged_in(outsider).get(reverse("rota:take", args=[request.pk])).status_code == 404


def test_team_calendar_renders_grid(logged_in, anna, add_shift, base_day):
    add_shift(anna, base_day, "N")
    response = logged_in(anna).get(reverse("rota:calendar") + f"?from={base_day.isoformat()}")
    assert response.status_code == 200
    assert b"Night cover" in response.content


def test_calendar_ignores_bad_date(logged_in, anna):
    assert logged_in(anna).get(reverse("rota:calendar") + "?from=yesterday").status_code == 200


def test_ical_feed(client, anna, add_shift, base_day):
    add_shift(anna, base_day, "N")
    token = anna.membership.calendar_token
    response = client.get(reverse("rota:ical", args=[token]))
    body = response.content.decode()
    assert response["Content-Type"].startswith("text/calendar")
    assert body.startswith("BEGIN:VCALENDAR\r\n")
    assert "SUMMARY:Night shift" in body
    assert body.count("BEGIN:VEVENT") == 1


def test_ical_feed_unknown_token(client, db):
    assert client.get(reverse("rota:ical", args=["nope"])).status_code == 404


def test_csp_header_is_strict(logged_in, anna):
    policy = logged_in(anna).get(reverse("rota:dashboard"))["Content-Security-Policy"]
    assert "script-src 'self'" in policy
    assert "unsafe-inline" not in policy


def test_seed_demo_command(db):
    call_command("seed_demo")
    assert Shift.objects.count() == 280
    assert SwapRequest.objects.filter(status=SwapRequest.Status.PENDING).exists()
    call_command("seed_demo")  # second run is a no-op
    assert Shift.objects.count() == 280
