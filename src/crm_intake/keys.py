"""Idempotence keys: the CRM refuses a duplicate even if the code is wrong.

Each key goes to a unique field. Keys are built from resolved records and numbers, never from a sentence written
by the model: two wordings of the same fact share one key.
"""

from __future__ import annotations

from math import floor, log10

from .resolution import account_key

KEYED_FACT_TYPES = ("mandate", "figure", "competitor", "ownership")  # the others are compared by their text


def round_significant(value: float, digits: int = 2) -> float:
    """19_600_000 -> 20_000_000: "19.6m" and "20m" are the same figure in a conversation."""
    if value == 0:
        return 0
    return round(value, -int(floor(log10(abs(value)))) + digits - 1)


def fact_key(
    fact_type: str,
    account: str,
    linked: str | None = None,
    indicator: str | None = None,
    value: float | None = None,
) -> str | None:
    """Key of a structured fact, None for the types without one.

    - figure: company, indicator and rounded value; the period is stored with the fact, not in its key;
    - mandate, competitor, ownership: company and linked company ("mandate|tirovane|quenby harcourt").
    """
    if fact_type not in KEYED_FACT_TYPES:
        return None
    if fact_type == "figure":
        if not indicator or value is None:
            raise ValueError("a figure without an indicator or a value has no key")
        return f"figure|{account_key(account)}|{indicator}|{round_significant(value):.0f}"
    if not linked:
        raise ValueError(f"a {fact_type} fact without a linked company has no key")
    return f"{fact_type}|{account_key(account)}|{account_key(linked)}"


def proposal_key(source: str, kind: str, target: str) -> str:
    """One proposal per source, kind of change and target."""
    return f"{source}|{kind}|{target}"
