import random
from datetime import date
from decimal import Decimal

import pytest

from poagent.synth.emails import fmt_date, fmt_number, make_voice, typo

RNG = random.Random(0)


@pytest.mark.parametrize(
    ("value", "style", "min_dec", "expected"),
    [
        (Decimal(4550), "de", 0, "4.550"),
        (Decimal(4550), "en", 0, "4,550"),
        (Decimal(800), "de", 0, "800"),
        (Decimal("0.5665"), "de", 2, "0,5665"),
        (Decimal("0.03"), "en", 2, "0.03"),
        (Decimal("1150.00"), "de", 2, "1.150,00"),
        (Decimal("3.5"), "de", 0, "3,5"),
        (Decimal("966"), "en", 2, "966.00"),
    ],
)
def test_fmt_number(value: Decimal, style: str, min_dec: int, expected: str) -> None:
    assert fmt_number(value, style, min_dec=min_dec) == expected  # type: ignore[arg-type]


def test_fmt_number_without_thousands_separator() -> None:
    assert fmt_number(Decimal(4550), "de", group=False) == "4550"


@pytest.mark.parametrize(
    ("day", "style", "lang", "locale", "expected"),
    [
        (date(2027, 5, 5), "day", "de", "dmy", "5. Mai 2027"),
        (date(2027, 3, 8), "day", "de", "dmy", "8. März 2027"),
        (date(2027, 4, 7), "day", "en", "dmy", "7 April 2027"),
        (date(2027, 5, 5), "day", "en", "mdy", "May 5, 2027"),
        (date(2027, 4, 5), "ambiguous", "en", "mdy", "04/05/2027"),
        (date(2027, 4, 9), "kw", "de", "dmy", "KW 14"),
        (date(2027, 4, 9), "kw", "en", "dmy", "CW 14"),
        (date(2027, 5, 14), "noyear", "de", "dmy", "14.05."),
        (date(2027, 5, 14), "noyear", "en", "mdy", "05/14"),
    ],
)
def test_fmt_date(day: date, style: str, lang: str, locale: str, expected: str) -> None:
    assert fmt_date(day, style, lang, locale, RNG) == expected  # type: ignore[arg-type]


def test_days_over_twelve_are_numeric_mostly() -> None:
    texts = {fmt_date(date(2027, 5, 21), "day", "de", "dmy", random.Random(i)) for i in range(40)}
    assert "21.05.2027" in texts
    assert texts <= {"21.05.2027", "21. Mai 2027"}
    assert fmt_date(date(2027, 5, 21), "day", "en", "mdy", random.Random(3)) in {
        "05/21/2027",
        "May 21, 2027",
    }


def test_typo_changes_one_long_word_and_leaves_short_text_alone() -> None:
    assert typo("Sechskantschraube M8", random.Random(1)) != "Sechskantschraube M8"
    assert typo("M8 A2", random.Random(1)) == "M8 A2"


def test_mixed_voice_uses_both_languages() -> None:
    voice = make_voice("mixed", "de")
    assert {voice.greeting, voice.lines} == {"de", "en"}
    assert set(make_voice("en", "en").model_dump().values()) == {"en"}
