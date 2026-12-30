"""Due dates computed from French time expressions, never by the model.

The model copies the expression as it was said ("dans six mois"); this module turns it into a date, counted from
the day of the source. Case, accents, apostrophes, hyphens and extra spaces are ignored, and the expression may
sit inside a longer phrase.

Recognised:

- "dans N mois | semaines | jours", also "d'ici N ..." and "d'ici à N ..."; months are calendar months, clamped to
  the end of the month (31 January + 1 month = 28 or 29 February);
- "fin d'année" (15 December), "début d'année" (15 January), "après l'été" (15 September), "à la rentrée"
  (10 September): the next occurrence strictly after the source.

Anything else gives None, and the task is proposed without a date. That includes phrases where a date would be a
guess: a qualifier that moves the reference point ("dans six mois après le closing", "10 jours ouvrés"), a named
year ("à la rentrée 2027"), the idioms "huit jours" and "quinze jours" (one and two weeks), and two expressions
that disagree.
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from datetime import date, datetime, timedelta

_NUMBER_WORDS = {
    "un": 1,
    "une": 1,
    "deux": 2,
    "trois": 3,
    "quatre": 4,
    "cinq": 5,
    "six": 6,
    "sept": 7,
    "huit": 8,
    "neuf": 9,
    "dix": 10,
    "onze": 11,
    "douze": 12,
    "dix huit": 18,
    "vingt quatre": 24,
}
_IDIOMATIC_DAY_COUNTS = frozenset({8, 15})

_APOSTROPHE = r"(?: ?' ?| )"  # possibly spaced, or dropped
_NAMED_DATES = (
    (re.compile(rf"\bfin (?:d{_APOSTROPHE}|de l{_APOSTROPHE})annee\b"), 12, 15),
    (re.compile(rf"\bdebut (?:d{_APOSTROPHE}|de l{_APOSTROPHE})annee\b"), 1, 15),
    (re.compile(rf"\bapres l{_APOSTROPHE}ete\b"), 9, 15),
    (re.compile(r"\ba la rentree\b"), 9, 10),
)
_NUMBER = r"(?P<number>\d{1,3}|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + ")"
_RELATIVE = re.compile(rf"\b(?:dans|d{_APOSTROPHE}ici(?: a)?) {_NUMBER} (?P<unit>mois|semaines?|jours?)\b")
_MONTHS = "janvier|fevrier|mars|avril|mai|juin|juillet|aout|septembre|octobre|novembre|decembre"
_QUALIFIER_AFTER = re.compile(
    r" (?:"
    r"et demie?"
    r"|prochaine?s?|derniere?s?|passee?s?"
    r"|fiscale?s?|comptables?|budgetaires?|scolaires?|universitaires?"
    r"|ouvres|ouvrables"
    r"|apres|a partir|a compter|suivant"
    r"|(?:19|20)\d\d|n ?[+-] ?\d"
    rf"|(?:de |d' ?)?(?:{_MONTHS})"
    r")\b"
)
_YEAR_MARKER = re.compile(r"\b(?:19|20)\d\d\b|\bn ?[+-] ?\d\b|\ban(?:nee)?s? (?:prochaine?|derniere?|passee?)\b")
_APOSTROPHES = str.maketrans({c: "'" for c in "\u2019\u2018\u02bc\u2032\uff07`\u00b4"})
_HYPHENS = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2212]")
_HYPHEN_BETWEEN_LETTERS = re.compile(r"(?<=[a-z])-(?=[a-z])")


def compute_due_date(expression: str | None, anchor: date) -> date | None:
    """The date a French expression means when said on `anchor`, or None when it is not certain."""
    if isinstance(anchor, datetime):
        anchor = anchor.date()
    if not isinstance(anchor, date):
        raise TypeError(f"the anchor must be a date, got {type(anchor).__name__}")
    if not isinstance(expression, str):
        return None
    text = _normalize(expression)
    found: set[date] = set()

    for match in _RELATIVE.finditer(text):
        due = _relative_date(match, anchor)
        if due is None or _QUALIFIER_AFTER.match(text, match.end()):
            return None
        found.add(due)
    for pattern, month, day in _NAMED_DATES:
        for match in pattern.finditer(text):
            if _QUALIFIER_AFTER.match(text, match.end()) or _YEAR_MARKER.search(text):
                return None
            found.add(_next_occurrence(anchor, month, day))
    return found.pop() if len(found) == 1 else None


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.translate(_APOSTROPHES))
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    text = _HYPHEN_BETWEEN_LETTERS.sub(" ", _HYPHENS.sub("-", text))  # dix-huit -> dix huit
    return " ".join(text.split())


def _relative_date(match: re.Match, anchor: date) -> date | None:
    token, unit = match["number"], match["unit"]
    count = int(token) if token.isdigit() else _NUMBER_WORDS[token]
    if count == 0:
        return None
    if unit == "mois":
        return _add_months(anchor, count)
    if unit.startswith("semaine"):
        return anchor + timedelta(weeks=count)
    return None if count in _IDIOMATIC_DAY_COUNTS else anchor + timedelta(days=count)


def _add_months(anchor: date, months: int) -> date:
    years, month_index = divmod(anchor.month - 1 + months, 12)
    year, month = anchor.year + years, month_index + 1
    return date(year, month, min(anchor.day, calendar.monthrange(year, month)[1]))


def _next_occurrence(anchor: date, month: int, day: int) -> date:
    candidate = date(anchor.year, month, day)
    return candidate if candidate > anchor else date(anchor.year + 1, month, day)
