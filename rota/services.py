"""Swap workflow and rota generation.

Views stay thin and call these functions. Every state change goes through
here, so the rules are checked in one place.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from . import patterns
from .models import Membership, Shift, ShiftType, SwapRequest, Team
from .rules import Interval, Limits, Violation, new_violations

LOOKAROUND = timedelta(days=10)


class SwapError(Exception):
    """The action is not allowed in the current state."""


class SwapBlocked(SwapError):
    """The swap would break a working-time rule for someone."""

    def __init__(self, problems: dict):
        self.problems = problems
        names = ", ".join(str(user) for user in problems)
        super().__init__(f"The swap would break working-time rules for {names}.")


def limits_for(team: Team) -> Limits:
    return Limits(
        min_rest=timedelta(hours=team.min_rest_hours),
        max_consecutive_days=team.max_consecutive_days,
        max_hours_7d=team.max_hours_7d,
    )


def to_interval(shift: Shift) -> Interval:
    start = timezone.localtime(shift.starts_at)
    end = timezone.localtime(shift.ends_at)
    return Interval(start, end, f"{shift.shift_type.name} shift on {start:%a %d %b}")


def _schedule_near(user, shifts: list[Shift]) -> list[Shift]:
    low = min(s.starts_at for s in shifts) - LOOKAROUND
    high = max(s.ends_at for s in shifts) + LOOKAROUND
    return list(Shift.objects.filter(worker=user, starts_at__lt=high, ends_at__gt=low).select_related("shift_type"))


def _diff(before: list[Shift], after: list[Shift], limits: Limits) -> list[Violation]:
    return new_violations([to_interval(s) for s in before], [to_interval(s) for s in after], limits)


def swap_problems(request: SwapRequest, taker, return_shift: Shift | None = None) -> dict:
    """What the swap would break, per person. Empty dict means it is fine."""
    shift = request.shift
    owner = request.requested_by
    limits = limits_for(shift.team)
    moved = [shift] + ([return_shift] if return_shift else [])

    taker_before = _schedule_near(taker, moved)
    taker_after = [s for s in taker_before if not return_shift or s.pk != return_shift.pk] + [shift]

    owner_before = _schedule_near(owner, moved)
    owner_after = [s for s in owner_before if s.pk != shift.pk] + ([return_shift] if return_shift else [])

    problems = {}
    for person, before, after in ((taker, taker_before, taker_after), (owner, owner_before, owner_after)):
        found = _diff(before, after, limits)
        if found:
            problems[person] = found
    return problems


def _team_of(user) -> Team:
    try:
        return user.membership.team
    except Membership.DoesNotExist as exc:
        raise SwapError("You are not in a team yet.") from exc


def _is_lead(user, team: Team) -> bool:
    membership = getattr(user, "membership", None)
    return bool(membership and membership.team_id == team.pk and membership.is_lead)


def offer_shift(shift: Shift, user, note: str = "") -> SwapRequest:
    if shift.worker_id != user.pk:
        raise SwapError("You can only offer your own shifts.")
    if not shift.is_future:
        raise SwapError("This shift has already started.")
    if shift.active_request():
        raise SwapError("This shift is already on the board.")
    return SwapRequest.objects.create(shift=shift, requested_by=user, note=note.strip())


def take(request: SwapRequest, taker, return_shift: Shift | None = None) -> SwapRequest:
    shift = request.shift
    if request.status != SwapRequest.Status.OPEN:
        raise SwapError("Someone else was faster. This request is no longer open.")
    if taker.pk == request.requested_by_id:
        raise SwapError("You cannot take your own shift.")
    if _team_of(taker).pk != shift.team_id:
        raise SwapError("This shift belongs to another team.")
    if not shift.is_future:
        raise SwapError("This shift has already started.")
    if return_shift is not None:
        if return_shift.worker_id != taker.pk:
            raise SwapError("You can only give back one of your own shifts.")
        if not return_shift.is_future:
            raise SwapError("The shift you offer back has already started.")

    problems = swap_problems(request, taker, return_shift)
    if problems:
        raise SwapBlocked(problems)

    request.taken_by = taker
    request.return_shift = return_shift
    if shift.team.requires_approval:
        request.status = SwapRequest.Status.PENDING
        request.save(update_fields=["taken_by", "return_shift", "status"])
        return request
    return _apply(request, decided_by=None)


def withdraw(request: SwapRequest, taker) -> SwapRequest:
    """The colleague changed their mind before the lead decided."""
    if request.status != SwapRequest.Status.PENDING or request.taken_by_id != taker.pk:
        raise SwapError("There is nothing to withdraw.")
    request.taken_by = None
    request.return_shift = None
    request.status = SwapRequest.Status.OPEN
    request.save(update_fields=["taken_by", "return_shift", "status"])
    return request


def cancel(request: SwapRequest, user) -> SwapRequest:
    if request.requested_by_id != user.pk:
        raise SwapError("Only the person who posted the shift can cancel it.")
    if request.status not in SwapRequest.ACTIVE:
        raise SwapError("This request is already closed.")
    request.status = SwapRequest.Status.CANCELLED
    request.save(update_fields=["status"])
    return request


def approve(request: SwapRequest, lead) -> SwapRequest:
    if not _is_lead(lead, request.shift.team):
        raise SwapError("Only a team lead can approve swaps.")
    if request.status != SwapRequest.Status.PENDING:
        raise SwapError("This request is not waiting for approval.")
    # The schedule may have changed since the colleague took the shift.
    problems = swap_problems(request, request.taken_by, request.return_shift)
    if problems:
        raise SwapBlocked(problems)
    return _apply(request, decided_by=lead)


def reject(request: SwapRequest, lead, comment: str = "") -> SwapRequest:
    if not _is_lead(lead, request.shift.team):
        raise SwapError("Only a team lead can reject swaps.")
    if request.status != SwapRequest.Status.PENDING:
        raise SwapError("This request is not waiting for approval.")
    request.status = SwapRequest.Status.REJECTED
    request.decided_by = lead
    request.decided_at = timezone.now()
    request.lead_comment = comment.strip()
    request.save(update_fields=["status", "decided_by", "decided_at", "lead_comment"])
    return request


@transaction.atomic
def _apply(request: SwapRequest, decided_by) -> SwapRequest:
    shift = Shift.objects.select_for_update().get(pk=request.shift_id)
    shift.worker = request.taken_by
    shift.save(update_fields=["worker"])
    moved_ids = [shift.pk]
    if request.return_shift_id:
        back = Shift.objects.select_for_update().get(pk=request.return_shift_id)
        back.worker = request.requested_by
        back.save(update_fields=["worker"])
        moved_ids.append(back.pk)

    request.status = SwapRequest.Status.APPROVED
    request.decided_by = decided_by
    request.decided_at = timezone.now()
    request.save(update_fields=["status", "decided_by", "decided_at"])

    # Any other open offer on these shifts no longer makes sense.
    SwapRequest.objects.filter(shift_id__in=moved_ids, status__in=SwapRequest.ACTIVE).exclude(pk=request.pk).update(
        status=SwapRequest.Status.CANCELLED
    )
    SwapRequest.objects.filter(return_shift_id__in=moved_ids, status=SwapRequest.Status.PENDING).exclude(
        pk=request.pk
    ).update(status=SwapRequest.Status.OPEN, taken_by=None, return_shift=None)
    return request


@dataclass
class RotaResult:
    created: int
    skipped: int


@transaction.atomic
def generate_rota(
    team: Team, members: list, pattern: str, start: date, days: int, stagger: int = 0, offset: int = 0
) -> RotaResult:
    """Fill the rota for ``members`` from a pattern.

    The first member starts ``offset`` days into the cycle and each next
    member ``stagger`` days later. Days that
    already have a shift for that person are skipped, so running it twice is
    safe.
    """
    types = {t.code: t for t in team.shift_types.all()}
    codes = {code for code in patterns.parse(pattern) if code}
    unknown = sorted(codes - types.keys())
    if unknown:
        raise patterns.PatternError(f"No shift type with code {', '.join(unknown)} in {team.name}.")

    created = skipped = 0
    for index, user in enumerate(members):
        existing = set(
            Shift.objects.filter(worker=user, day__gte=start, day__lt=start + timedelta(days=days)).values_list(
                "day", flat=True
            )
        )
        new_shifts = []
        for day, code in patterns.expand(pattern, start, days, offset=offset + index * stagger):
            if day in existing:
                skipped += 1
                continue
            shift_type: ShiftType = types[code]
            starts_at, ends_at = shift_type.bounds_for(day)
            new_shifts.append(
                Shift(team=team, worker=user, shift_type=shift_type, day=day, starts_at=starts_at, ends_at=ends_at)
            )
        Shift.objects.bulk_create(new_shifts)
        created += len(new_shifts)
    return RotaResult(created=created, skipped=skipped)
