"""Due dates from French expressions: right, or None. Never a guess."""

from datetime import date, datetime

import pytest

from crm_intake.dates import compute_due_date

DAY = date(2026, 11, 18)


@pytest.mark.parametrize(
    "expression, anchor, expected",
    [
        ("dans trois mois", DAY, date(2027, 2, 18)),
        ("dans 3 mois", DAY, date(2027, 2, 18)),
        ("dans 36 mois", DAY, date(2029, 11, 18)),
        ("dans 1 mois", date(2027, 1, 31), date(2027, 2, 28)),
        ("dans un mois", date(2028, 1, 31), date(2028, 2, 29)),
        ("dans six mois", date(2026, 8, 31), date(2027, 2, 28)),
        ("dans une semaine", DAY, date(2026, 11, 25)),
        ("d'ici 3 semaines", DAY, date(2026, 12, 9)),
        ("dans un jour", DAY, date(2026, 11, 19)),
        ("dans 30 jours", DAY, date(2026, 12, 18)),
    ],
)
def test_relative_expressions(expression, anchor, expected):
    assert compute_due_date(expression, anchor) == expected


@pytest.mark.parametrize(
    "word, month",
    [("un", 2), ("une", 2), ("deux", 3), ("trois", 4), ("quatre", 5), ("cinq", 6), ("six", 7), ("sept", 8)]
    + [("huit", 9), ("neuf", 10), ("dix", 11), ("onze", 12), ("douze", 13), ("dix-huit", 19), ("vingt-quatre", 25)]
    + [("Dix\u2011Huit", 19)],  # non-breaking hyphen
)
def test_number_words(word, month):
    years, month = divmod(month - 1, 12)
    assert compute_due_date(f"dans {word} mois", date(2026, 1, 15)) == date(2026 + years, month + 1, 15)


@pytest.mark.parametrize(
    "expression",
    [
        "d'ici trois mois",
        "d\u2019ici à trois mois",
        "   DANS    TROIS\tMOIS  ",
        "on le relance dans trois mois, pas avant",
        "dans trois mois, soit dans 3 mois",
    ],
)
def test_the_same_date_in_other_words(expression):
    assert compute_due_date(expression, DAY) == date(2027, 2, 18)


@pytest.mark.parametrize(
    "expression, anchor, expected",
    [
        ("fin d'année", DAY, date(2026, 12, 15)),
        ("fin de l'année", date(2026, 12, 15), date(2027, 12, 15)),  # strictly after the source
        ("FIN D\u2019ANNEE", DAY, date(2026, 12, 15)),
        ("fin d annee", DAY, date(2026, 12, 15)),
        ("début d'année", DAY, date(2027, 1, 15)),
        ("après l'été", date(2026, 6, 1), date(2026, 9, 15)),
        ("après l'été", DAY, date(2027, 9, 15)),
        ("à la rentrée", date(2026, 9, 10), date(2027, 9, 10)),
        ("on se revoit à la rentrée pour en parler", date(2026, 6, 30), date(2026, 9, 10)),
    ],
)
def test_named_dates(expression, anchor, expected):
    assert compute_due_date(expression, anchor) == expected


@pytest.mark.parametrize(
    "expression",
    [
        "bientôt",
        "",
        "Q2",
        "la semaine prochaine",
        "trois mois",  # could be "il y a trois mois"
        "il y a trois mois",
        "dans les trois mois",  # within, not in
        "dans 6 à 9 mois",
        "dans six mois et demi",
        "dans six mois après le closing",
        "dans un an",
        "dans vingt mois",
        "dans 0 mois",
        "dans huit jours",  # a week
        "dans 15 jours",  # two weeks
        "dans 10 jours ouvrés",
        "fin d'année prochaine",
        "fin d'année N+1",
        "fin d'année scolaire",
        "à la rentrée 2027",
        "à la rentrée de janvier",
        "l'an prochain, en fin d'année",
        "entre début d'année et fin d'année",
        "dans six mois ou à la rentrée",
        "le chantier a été très long",  # "été" is also a past participle
        "in six months",  # only French is understood
        None,
    ],
)
def test_no_date_rather_than_a_guess(expression):
    assert compute_due_date(expression, DAY) is None


def test_the_anchor_is_a_date():
    assert compute_due_date("dans trois mois", datetime(2026, 11, 18, 14, 30)) == date(2027, 2, 18)
    with pytest.raises(TypeError):
        compute_due_date("dans trois mois", "2026-11-18")
