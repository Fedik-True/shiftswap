from rota.ical import _escape, _fold


def test_escape_special_characters():
    assert _escape("a,b;c\\d\ne") == "a\\,b\\;c\\\\d\\ne"


def test_short_lines_are_untouched():
    assert _fold("SUMMARY:Day shift") == "SUMMARY:Day shift"


def test_long_lines_are_folded_at_75_octets():
    folded = _fold("DESCRIPTION:" + "x" * 200)
    parts = folded.split("\r\n")
    assert all(len(p.encode()) <= 75 for p in parts)
    assert all(p.startswith(" ") for p in parts[1:])
    assert "".join(p[1:] if i else p for i, p in enumerate(parts)) == "DESCRIPTION:" + "x" * 200


def test_folding_never_splits_a_multibyte_character():
    text = "X-WR-CALNAME:" + "Šichty tímu č. 4, " * 8
    folded = _fold(text)
    for part in folded.split("\r\n"):
        part.encode("utf-8").decode("utf-8")
        assert len(part.encode("utf-8")) <= 75
