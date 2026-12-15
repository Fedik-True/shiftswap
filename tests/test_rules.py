from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from rota.rules import Interval, Limits, check, check_consecutive, check_rest, check_weekly_hours, new_violations

TZ = ZoneInfo("Europe/Bratislava")
REST = timedelta(hours=11)


def day(d: int, month: int = 3) -> Interval:
    start = datetime(2026, month, d, 6, tzinfo=TZ)
    return Interval(start, start + timedelta(hours=12), f"Day shift {d}")


def night(d: int, month: int = 3) -> Interval:
    start = datetime(2026, month, d, 18, tzinfo=TZ)
    return Interval(start, start + timedelta(hours=12), f"Night shift {d}")


def test_day_then_day_is_fine():
    assert check_rest([day(2), day(3)], REST) == []


def test_night_followed_by_morning_has_no_rest():
    found = check_rest([night(2), day(3)], REST)
    assert [v.rule for v in found] == ["rest"]
    assert "Only 0 h of rest" in found[0].message


def test_short_gap_reports_exact_hours():
    early_late = Interval(datetime(2026, 3, 3, 14, tzinfo=TZ), datetime(2026, 3, 3, 22, tzinfo=TZ), "Late")
    early_next = Interval(datetime(2026, 3, 4, 6, tzinfo=TZ), datetime(2026, 3, 4, 14, tzinfo=TZ), "Early")
    found = check_rest([early_late, early_next], REST)
    assert "Only 8 h of rest" in found[0].message


def test_overlap_is_its_own_rule():
    found = check_rest(
        [day(2), Interval(datetime(2026, 3, 2, 10, tzinfo=TZ), datetime(2026, 3, 2, 14, tzinfo=TZ))], REST
    )
    assert [v.rule for v in found] == ["overlap"]


def test_order_of_input_does_not_matter():
    assert check_rest([day(3), night(2)], REST) == check_rest([night(2), day(3)], REST)


def test_six_days_in_a_row_is_allowed_seven_is_not():
    six = [day(d) for d in range(2, 8)]
    assert check_consecutive(six, 6) == []
    found = check_consecutive(six + [day(8)], 6)
    assert len(found) == 1
    assert "day 7 in a row" in found[0].message


def test_break_resets_the_run():
    shifts = [day(d) for d in (2, 3, 4, 5, 6, 7, 9, 10, 11)]
    assert check_consecutive(shifts, 6) == []


def test_night_shift_counts_for_the_day_it_starts():
    # Nights from the 2nd to the 7th are six days, even though the last one ends on the 8th.
    assert check_consecutive([night(d) for d in range(2, 8)], 6) == []


def test_weekly_hours_at_the_limit_pass():
    assert check_weekly_hours([day(d) for d in range(2, 7)], 60) == []


def test_weekly_hours_over_the_limit_fail_once():
    found = check_weekly_hours([day(d) for d in range(2, 8)], 60)
    assert len(found) == 1
    assert "72 h" in found[0].message


def test_night_over_october_clock_change_is_13_hours():
    # Clocks go back on 25 Oct 2026, so this night is one hour longer.
    start = datetime(2026, 10, 24, 18, tzinfo=TZ)
    end = datetime(2026, 10, 25, 6, tzinfo=TZ)
    assert Interval(start, end).hours == 13


def test_rest_over_march_clock_change_is_one_hour_shorter():
    # Clocks go forward on 29 Mar 2026. 18:00 to 06:00 is only 11 real hours.
    finish = datetime(2026, 3, 28, 18, tzinfo=TZ)
    morning = datetime(2026, 3, 29, 6, tzinfo=TZ)
    shifts = [
        Interval(finish - timedelta(hours=12), finish, "Day"),
        Interval(morning, morning + timedelta(hours=12), "Day"),
    ]
    assert check_rest(shifts, REST) == []
    assert [v.rule for v in check_rest(shifts, timedelta(hours=12))] == ["rest"]


def test_new_violations_ignore_existing_problems():
    limits = Limits()
    before = [night(2), day(3), day(10)]  # already broken on the 3rd
    after = before + [night(11)]  # adds a clean night, no new problem
    assert check(before, limits)
    assert new_violations(before, after, limits) == []


def test_new_violations_catch_what_the_change_adds():
    limits = Limits()
    before = [day(2)]
    after = [day(2), night(1)]
    found = new_violations(before, after, limits)
    assert [v.rule for v in found] == ["rest"]
