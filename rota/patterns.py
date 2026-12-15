"""Rotation patterns written as short strings.

``DDNN----`` means two day shifts, two night shifts, four days off, and then
it starts again. Letters are shift type codes, ``-`` or ``.`` is a day off.
Spaces are ignored, so ``DDNN ----`` works too.
"""

from __future__ import annotations

from datetime import date, timedelta

OFF_MARKS = {"-", "."}


class PatternError(ValueError):
    pass


def parse(pattern: str) -> list[str | None]:
    cleaned = "".join(pattern.split())
    if not cleaned:
        raise PatternError("The pattern is empty.")
    codes: list[str | None] = []
    for char in cleaned:
        if char in OFF_MARKS:
            codes.append(None)
        elif char.isalpha() and char.isascii():
            codes.append(char.upper())
        else:
            raise PatternError(f"Unexpected character {char!r}. Use shift codes like D or N, and - for a day off.")
    if all(code is None for code in codes):
        raise PatternError("The pattern has no working days.")
    return codes


def expand(pattern: str, start: date, days: int, offset: int = 0) -> list[tuple[date, str]]:
    """Return ``(date, code)`` for every working day in the period.

    ``offset`` moves the starting point inside the cycle. Four crews on the
    same 8-day pattern with offsets 0, 2, 4 and 6 cover every day and night.
    """
    if days < 1:
        raise PatternError("Generate at least one day.")
    codes = parse(pattern)
    result = []
    for n in range(days):
        code = codes[(n + offset) % len(codes)]
        if code:
            result.append((start + timedelta(days=n), code))
    return result
