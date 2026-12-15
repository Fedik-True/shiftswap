from datetime import date, time, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from rota.models import Membership, Shift, ShiftType, Team


@pytest.fixture(autouse=True)
def fast_passwords(settings):
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture
def team(db):
    team = Team.objects.create(name="Test crew")
    ShiftType.objects.create(team=team, name="Day", code="D", start_time=time(6), hours=12, tone=1)
    ShiftType.objects.create(team=team, name="Night", code="N", start_time=time(18), hours=12, tone=2)
    return team


@pytest.fixture
def make_user(team):
    def make(username, lead=False, crew=""):
        user = get_user_model().objects.create_user(username, password="pw-for-tests-123", first_name=username.title())
        Membership.objects.create(user=user, team=team, is_lead=lead, crew=crew)
        return user

    return make


@pytest.fixture
def anna(make_user):
    return make_user("anna")


@pytest.fixture
def boris(make_user):
    return make_user("boris")


@pytest.fixture
def lead(make_user):
    return make_user("lead", lead=True)


@pytest.fixture
def base_day() -> date:
    """A Monday far enough ahead that every shift counts as future."""
    start = timezone.localdate() + timedelta(days=14)
    return start - timedelta(days=start.weekday())


@pytest.fixture
def add_shift(team):
    def add(user, day: date, code: str = "D") -> Shift:
        shift_type = team.shift_types.get(code=code)
        starts_at, ends_at = shift_type.bounds_for(day)
        return Shift.objects.create(
            team=team, worker=user, shift_type=shift_type, day=day, starts_at=starts_at, ends_at=ends_at
        )

    return add
