from datetime import timedelta

import pytest
from django.utils import timezone

from rota import services
from rota.models import Shift, SwapRequest


def test_offer_puts_shift_on_board(anna, add_shift, base_day):
    shift = add_shift(anna, base_day)
    request = services.offer_shift(shift, anna, "  dentist  ")
    assert request.status == SwapRequest.Status.OPEN
    assert request.note == "dentist"


def test_cannot_offer_someone_elses_shift(anna, boris, add_shift, base_day):
    shift = add_shift(anna, base_day)
    with pytest.raises(services.SwapError, match="your own"):
        services.offer_shift(shift, boris)


def test_cannot_offer_the_same_shift_twice(anna, add_shift, base_day):
    shift = add_shift(anna, base_day)
    services.offer_shift(shift, anna)
    with pytest.raises(services.SwapError, match="already on the board"):
        services.offer_shift(shift, anna)


def test_cannot_offer_a_past_shift(team, anna):
    day = timezone.localdate() - timedelta(days=3)
    shift_type = team.shift_types.get(code="D")
    starts_at, ends_at = shift_type.bounds_for(day)
    shift = Shift.objects.create(
        team=team, worker=anna, shift_type=shift_type, day=day, starts_at=starts_at, ends_at=ends_at
    )
    with pytest.raises(services.SwapError, match="already started"):
        services.offer_shift(shift, anna)


def test_take_waits_for_lead(anna, boris, add_shift, base_day):
    request = services.offer_shift(add_shift(anna, base_day), anna)
    services.take(request, boris)
    request.refresh_from_db()
    assert request.status == SwapRequest.Status.PENDING
    assert request.taken_by == boris
    assert Shift.objects.get(pk=request.shift_id).worker == anna


def test_take_is_blocked_by_rest_rule(anna, boris, add_shift, base_day):
    # Boris works the night before, so the morning shift would leave him zero rest.
    add_shift(boris, base_day - timedelta(days=1), "N")
    request = services.offer_shift(add_shift(anna, base_day, "D"), anna)
    with pytest.raises(services.SwapBlocked) as blocked:
        services.take(request, boris)
    assert boris in blocked.value.problems
    assert blocked.value.problems[boris][0].rule == "rest"
    request.refresh_from_db()
    assert request.status == SwapRequest.Status.OPEN


def test_trade_checks_the_original_owner_too(anna, boris, add_shift, base_day):
    # Anna has a day shift on the 2nd. Getting Boris's night on the 1st would leave her no rest.
    offered = add_shift(anna, base_day + timedelta(days=5), "D")
    add_shift(anna, base_day + timedelta(days=2), "D")
    back = add_shift(boris, base_day + timedelta(days=1), "N")
    request = services.offer_shift(offered, anna)
    with pytest.raises(services.SwapBlocked) as blocked:
        services.take(request, boris, back)
    assert anna in blocked.value.problems


def test_cannot_take_own_shift(anna, add_shift, base_day):
    request = services.offer_shift(add_shift(anna, base_day), anna)
    with pytest.raises(services.SwapError, match="your own shift"):
        services.take(request, anna)


def test_second_taker_is_too_late(anna, boris, make_user, add_shift, base_day):
    cyril = make_user("cyril")
    request = services.offer_shift(add_shift(anna, base_day), anna)
    services.take(request, boris)
    with pytest.raises(services.SwapError, match="faster"):
        services.take(request, cyril)


def test_approve_moves_both_shifts(anna, boris, lead, add_shift, base_day):
    offered = add_shift(anna, base_day)
    back = add_shift(boris, base_day + timedelta(days=3))
    request = services.offer_shift(offered, anna)
    services.take(request, boris, back)
    services.approve(request, lead)
    offered.refresh_from_db()
    back.refresh_from_db()
    request.refresh_from_db()
    assert offered.worker == boris
    assert back.worker == anna
    assert request.status == SwapRequest.Status.APPROVED
    assert request.decided_by == lead


def test_only_lead_can_approve(anna, boris, add_shift, base_day):
    request = services.offer_shift(add_shift(anna, base_day), anna)
    services.take(request, boris)
    with pytest.raises(services.SwapError, match="team lead"):
        services.approve(request, boris)


def test_approve_rechecks_rules(anna, boris, lead, add_shift, base_day):
    request = services.offer_shift(add_shift(anna, base_day, "D"), anna)
    services.take(request, boris)
    # Boris got a night before it in the meantime.
    add_shift(boris, base_day - timedelta(days=1), "N")
    with pytest.raises(services.SwapBlocked):
        services.approve(request, lead)
    request.refresh_from_db()
    assert request.status == SwapRequest.Status.PENDING


def test_reject_keeps_shift_and_saves_comment(anna, boris, lead, add_shift, base_day):
    shift = add_shift(anna, base_day)
    request = services.offer_shift(shift, anna)
    services.take(request, boris)
    services.reject(request, lead, "short on days")
    request.refresh_from_db()
    shift.refresh_from_db()
    assert request.status == SwapRequest.Status.REJECTED
    assert request.lead_comment == "short on days"
    assert shift.worker == anna


def test_without_approval_take_is_immediate(team, anna, boris, add_shift, base_day):
    team.requires_approval = False
    team.save()
    shift = add_shift(anna, base_day)
    request = services.offer_shift(shift, anna)
    services.take(request, boris)
    shift.refresh_from_db()
    assert shift.worker == boris
    assert request.status == SwapRequest.Status.APPROVED


def test_withdraw_puts_it_back_on_board(anna, boris, add_shift, base_day):
    request = services.offer_shift(add_shift(anna, base_day), anna)
    services.take(request, boris)
    services.withdraw(request, boris)
    request.refresh_from_db()
    assert request.status == SwapRequest.Status.OPEN
    assert request.taken_by is None


def test_cancel_by_owner_only(anna, boris, add_shift, base_day):
    request = services.offer_shift(add_shift(anna, base_day), anna)
    with pytest.raises(services.SwapError):
        services.cancel(request, boris)
    services.cancel(request, anna)
    assert request.status == SwapRequest.Status.CANCELLED


def test_approval_closes_other_offers_of_moved_shifts(anna, boris, lead, add_shift, base_day):
    offered = add_shift(anna, base_day)
    back = add_shift(boris, base_day + timedelta(days=3))
    boris_offer = services.offer_shift(back, boris)
    request = services.offer_shift(offered, anna)
    services.take(request, boris, back)
    services.approve(request, lead)
    boris_offer.refresh_from_db()
    assert boris_offer.status == SwapRequest.Status.CANCELLED
