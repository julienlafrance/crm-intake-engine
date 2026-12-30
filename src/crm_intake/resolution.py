"""Which company does a name stand for? Deterministic, offline.

A name is `CERTAIN` only when it is proven: equal to the record's name once legal forms are removed, or equal to
one of its aliases. A name that merely looks like a record is a `CANDIDATE`, however close: the engine turns it
into a question for a person, never into a link.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

from rapidfuzz import fuzz

from .config import STAFF_DOMAINS

CERTAIN, CANDIDATE, NEW = "certain", "candidate", "new"

# Legal forms and filler words that do not distinguish two companies (accents already stripped).
STOP_WORDS = frozenset({"groupe", "sas", "sa", "sarl", "holding", "group", "industries", "ste"})

# Hosts that say nothing about a company. Compared by equality, never by suffix.
PUBLIC_MAIL_HOSTS = frozenset(
    {
        "gmail.com",
        "outlook.com",
        "hotmail.com",
        "yahoo.fr",
        "orange.fr",
        "free.fr",
        "laposte.net",
        "icloud.com",
    }
)

NEAR_IDENTICAL = 92  # token_sort_ratio, same number of words: this look-alike hides the weaker ones
LOOK_ALIKE = 70  # token_sort_ratio from which a record is worth asking about
MIN_FUZZY_LENGTH = 4  # a shorter single word is matched by equality or alias only

_LIGATURES = str.maketrans({"œ": "oe", "æ": "ae", "ß": "ss"})
_INITIALISM = re.compile(r"(?<![a-z0-9])(?:[a-z]\.)+[a-z](?![a-z0-9])\.?")  # "s.a.s." -> "sas"
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_HOST = re.compile(r"(?:[a-z0-9-]+\.)+(?:[a-z]{2,}|xn--[a-z0-9-]+)")


# --- Comparable forms and keys ---------------------------------------------------------------------------


def _tokens(text: str | None) -> list[str]:
    text = (text or "").lower().translate(_LIGATURES)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = _INITIALISM.sub(lambda m: m.group(0).replace(".", "") + " ", text)
    return _NON_ALNUM.sub(" ", text).split()


def alias_form(text: str | None) -> str:
    """Form used to compare aliases. Stop words are kept: "Quenby Industries" is not the alias "Quenby"."""
    return " ".join(_tokens(text))


@lru_cache(maxsize=8192)
def normalize_name(name: str | None) -> str:
    """Comparable form of a company name: "Groupe Talmeric" and "Talmeric SAS" both give "talmeric".

    A name made only of stop words keeps them, so that the result is never empty by accident.
    """
    tokens = _tokens(name)
    return " ".join([t for t in tokens if t not in STOP_WORDS] or tokens)


def account_key(name: str | None) -> str:
    """Unique key of a company in the CRM: its normalized name."""
    key = normalize_name(name)
    if not key:
        raise ValueError(f"no account key: the name is empty or has no letter ({name!r})")
    return key


def mail_host(address_or_url: str | None, excluded: Collection[str] = PUBLIC_MAIL_HOSTS | STAFF_DOMAINS) -> str | None:
    """Full host of a mail address or URL, without "www."; None when absent, invalid or in `excluded`."""
    text = (address_or_url or "").strip()
    bracketed = re.search(r"<([^<>]+)>", text)  # "Name <address>"
    if bracketed:
        text = bracketed.group(1).strip()
    if text.lower().startswith("mailto:"):
        text = text[len("mailto:") :]
    if "://" not in text and "@" in text:
        host = re.split(r"[/?#\s>]", text.rsplit("@", 1)[1], maxsplit=1)[0]
    else:
        try:
            host = urlsplit(text if "://" in text else "//" + text).hostname or ""
        except ValueError:
            return None
    host = host.strip().rstrip(".").lower().removeprefix("www.")
    return host if _HOST.fullmatch(host) and host not in excluded else None


def contact_key(first_name: str | None, last_name: str | None, email: str | None, account: str | None) -> str:
    """Unique key of a person: the mail address, else "<initial> <last name>|<company key>"."""
    if email and "@" in email:
        return email.strip().lower()
    last = " ".join(_tokens(last_name))
    if not last:
        raise ValueError("no contact key: neither a mail address nor a last name")
    first = _tokens(first_name)
    person = f"{first[0][0]} {last}" if first else last
    return f"{person}|{normalize_name(account)}"


# --- Matching --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Known:
    """A company of the CRM as the matcher sees it."""

    name: str
    aliases: tuple[str, ...] = ()
    record: Any = None


@dataclass(frozen=True)
class Match:
    known: Known
    score: float  # token_sort_ratio of the normalized names; 100 for an equality or an alias
    reason: str

    @property
    def name(self) -> str:
        return self.known.name


@dataclass(frozen=True)
class Resolution:
    status: str
    matches: tuple[Match, ...]  # best first; empty when the status is NEW
    score: float  # best score seen
    reason: str

    @property
    def names(self) -> list[str]:
        return [m.name for m in self.matches]

    @property
    def records(self) -> list[Any]:
        return [m.known.record for m in self.matches]


def match(mention: str, companies: Iterable[Known]) -> Resolution:
    """Resolve a company name against the known companies.

    - CERTAIN: one company whose normalized name, or an alias, equals the mention.
    - CANDIDATE: a near-identical name (alone if there is one), a look-alike, a mention whose words are part of a
      longer name, or several companies proven at once.
    - NEW: nothing close. It means "could be proposed for creation", never "create it".

    token_set_ratio is not used: it gives 100 to any subset of words.
    """
    normalized = normalize_name(mention)
    if not normalized:
        return Resolution(NEW, (), 0.0, "empty name")
    fuzzy_allowed = len(normalized.split()) > 1 or len(normalized) >= MIN_FUZZY_LENGTH

    proven: list[Match] = []
    near_identical: list[Match] = []
    look_alikes: list[Match] = []
    best_seen = 0.0
    for company in companies:
        proof = _proof(mention, normalized, company)
        if proof:
            proven.append(Match(company, 100.0, proof))
        elif fuzzy_allowed:
            form = normalize_name(company.name)
            score = fuzz.token_sort_ratio(normalized, form)
            best_seen = max(best_seen, score)
            same_length = len(form.split()) == len(normalized.split())
            if score >= NEAR_IDENTICAL and same_length:
                near_identical.append(Match(company, score, f"similarity {score:.1f}, same number of words"))
            elif score >= LOOK_ALIKE:
                look_alikes.append(Match(company, score, f"similarity {score:.1f}"))
            elif set(normalized.split()) < set(form.split()):
                look_alikes.append(Match(company, score, f"part of the name, similarity {score:.1f}"))

    if len(proven) == 1:
        return Resolution(CERTAIN, tuple(proven), 100.0, proven[0].reason)
    for found in (proven, near_identical, look_alikes):
        if found:
            ranked = tuple(sorted(found, key=lambda m: (-m.score, m.name)))
            reason = ranked[0].reason if len(ranked) == 1 else f"{len(ranked)} possible companies"
            return Resolution(CANDIDATE, ranked, ranked[0].score, reason)
    if not fuzzy_allowed:
        return Resolution(NEW, (), 0.0, f"single word under {MIN_FUZZY_LENGTH} letters, neither a name nor an alias")
    return Resolution(NEW, (), best_seen, f"no close company (best similarity {best_seen:.1f})")


def _proof(mention: str, normalized: str, company: Known) -> str | None:
    if normalized == normalize_name(company.name):
        return "same name once normalized"
    alias = next((a for a in company.aliases if alias_form(a) == alias_form(mention)), None)
    return f'alias "{alias}"' if alias is not None else None
