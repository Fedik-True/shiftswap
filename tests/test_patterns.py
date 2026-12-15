from datetime import date

import pytest

from rota import services
from rota.models import Shift
from rota.patterns import PatternError, expand, parse


def test_parse_reads_codes_and_days_off():
    assert parse("DDNN----") == ["D", "D", "N", "N", None, None, None, None]


def test_parse_ignores_spaces_and_case():
    assert parse("dd nn ..") == ["D", "D", "N", "N", None, None]


@pytest.mark.parametrize("bad", ["", "   ", "----", "DD2N", "DÁN"])
def test_parse_rejects_bad_patterns(bad):
    with pytest.raises(PatternError):
        parse(bad)


def test_expand_repeats_the_cycle():
    result = expand("DN-", date(2026, 1, 5), days=6)
    assert result == [
        (date(2026, 1, 5), "D"),
        (date(2026, 1, 6), "N"),
        (date(2026, 1, 8), "D"),
        (date(2026, 1, 9), "N"),
    ]


def test_four_crews_cover_every_day_and_night():
    start = date(2026, 1, 5)
    covered = {}
    for offset in (0, 2, 4, 6):
        for day, code in expand("DDNN----", start, days=16, offset=offset):
            covered.setdefault(day, []).append(code)
    assert len(covered) == 16
    assert all(sorted(codes) == ["D", "N"] for codes in covered.values())


def test_generate_rota_creates_shifts(team, anna, boris, base_day):
    result = services.generate_rota(team, [anna, boris], "DDNN----", base_day, days=16, stagger=4)
    assert result.created == 16
    assert Shift.objects.filter(worker=anna).count() == 8
    first = Shift.objects.filter(worker=anna).first()
    assert first.day == base_day and first.shift_type.code == "D"


def test_generate_rota_twice_does_not_duplicate(team, anna, base_day):
    services.generate_rota(team, [anna], "DDNN----", base_day, days=8)
    again = services.generate_rota(team, [anna], "DDNN----", base_day, days=8)
    assert again.created == 0
    assert again.skipped == 4


def test_generate_rota_refuses_unknown_codes(team, anna, base_day):
    with pytest.raises(PatternError, match="No shift type with code X"):
        services.generate_rota(team, [anna], "DDX-", base_day, days=4)


def test_night_shift_ends_next_morning(team, base_day):
    night = team.shift_types.get(code="N")
    starts_at, ends_at = night.bounds_for(base_day)
    assert (starts_at.hour, ends_at.hour) == (18, 6)
    assert ends_at.date() == date.fromordinal(base_day.toordinal() + 1)
