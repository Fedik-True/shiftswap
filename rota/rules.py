"""Working-time rules for one person's schedule.

The functions here work on plain intervals, not on database rows. That keeps
them easy to test and lets the app ask "what if" before a swap goes through.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


def elapsed(start: datetime, end: datetime) -> timedelta:
    """Real time between two moments.

    Python subtracts two datetimes in the same zone by wall clock, so a night
    shift over the October clock change would look 12 hours long instead of
    13. Going through UTC avoids that.
    """
    if start.tzinfo is not None and end.tzinfo is not None:
        return end.astimezone(UTC) - start.astimezone(UTC)
    return end - start


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime
    label: str = "Shift"

    @property
    def hours(self) -> float:
        return elapsed(self.start, self.end).total_seconds() / 3600


@dataclass(frozen=True)
class Limits:
    min_rest: timedelta = timedelta(hours=11)
    max_consecutive_days: int = 6
    max_hours_7d: float = 60


@dataclass(frozen=True)
class Violation:
    rule: str
    at: datetime
    message: str

    @property
    def key(self) -> tuple[str, datetime]:
        return (self.rule, self.at)


def _hours(td: timedelta | float) -> str:
    value = td.total_seconds() / 3600 if isinstance(td, timedelta) else td
    return f"{value:g} h" if float(value).is_integer() else f"{value:.1f} h"


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def check_rest(intervals: Iterable[Interval], min_rest: timedelta) -> list[Violation]:
    """Flag overlapping shifts and gaps shorter than the minimum rest."""
    ordered = sorted(intervals, key=lambda i: i.start)
    found = []
    for prev, nxt in zip(ordered, ordered[1:], strict=False):
        gap = elapsed(prev.end, nxt.start)
        if gap < timedelta(0):
            if (prev.start, prev.end) == (nxt.start, nxt.end):
                message = f"Already working at that time ({_lower_first(prev.label)})."
            else:
                message = f"{nxt.label} overlaps the {_lower_first(prev.label)}."
            found.append(Violation("overlap", nxt.start, message))
        elif gap < min_rest:
            found.append(
                Violation(
                    "rest",
                    nxt.start,
                    f"Only {_hours(gap)} of rest before the {_lower_first(nxt.label)} (minimum is {_hours(min_rest)}).",
                )
            )
    return found


def check_consecutive(intervals: Iterable[Interval], max_days: int) -> list[Violation]:
    """Flag the first day of every run that is longer than ``max_days``.

    A shift belongs to the day it starts on, so a night shift from Monday
    18:00 to Tuesday 06:00 counts as Monday.
    """
    first_start: dict = {}
    for interval in sorted(intervals, key=lambda i: i.start):
        first_start.setdefault(interval.start.date(), interval.start)

    found = []
    run = 0
    previous = None
    for day in sorted(first_start):
        run = run + 1 if previous is not None and day - previous == timedelta(days=1) else 1
        if run == max_days + 1:
            found.append(
                Violation(
                    "consecutive",
                    first_start[day],
                    f"{day:%a %d %b} would be day {run} in a row (limit is {max_days}).",
                )
            )
        previous = day
    return found


def check_weekly_hours(intervals: Iterable[Interval], max_hours: float) -> list[Violation]:
    """Flag any 7-day window (starting at a shift) with more than ``max_hours``."""
    ordered = sorted(intervals, key=lambda i: i.start)
    found = []
    covered_until = None
    for anchor in ordered:
        window_start = anchor.start
        window_end = window_start + timedelta(days=7)
        total = 0.0
        for interval in ordered:
            overlap = elapsed(max(interval.start, window_start), min(interval.end, window_end))
            if overlap > timedelta(0):
                total += overlap.total_seconds() / 3600
        if total > max_hours + 1e-9 and (covered_until is None or window_start >= covered_until):
            found.append(
                Violation(
                    "weekly_hours",
                    window_start,
                    f"{_hours(total)} in the 7 days from {window_start:%a %d %b} (limit is {_hours(max_hours)}).",
                )
            )
            covered_until = window_end
    return found


def check(intervals: Iterable[Interval], limits: Limits) -> list[Violation]:
    items = list(intervals)
    found = (
        check_rest(items, limits.min_rest)
        + check_consecutive(items, limits.max_consecutive_days)
        + check_weekly_hours(items, limits.max_hours_7d)
    )
    return sorted(found, key=lambda v: (v.at, v.rule))


def new_violations(before: Iterable[Interval], after: Iterable[Interval], limits: Limits) -> list[Violation]:
    """Problems that exist after a change but not before it.

    A schedule that already breaks a rule should not block an unrelated swap,
    so only the difference counts.
    """
    existing = {v.key for v in check(before, limits)}
    return [v for v in check(after, limits) if v.key not in existing]
