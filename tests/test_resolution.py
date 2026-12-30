"""Which record is this name? The dangerous answers are the confident ones."""

import pytest

from crm_intake.config import STAFF_DOMAINS
from crm_intake.resolution import (
    CANDIDATE,
    CERTAIN,
    NEAR_IDENTICAL,
    NEW,
    PUBLIC_MAIL_HOSTS,
    Known,
    account_key,
    contact_key,
    mail_host,
    match,
    normalize_name,
)

from .helpers import snapshot

COMPANIES = snapshot().companies

PROVEN = [
    ("Groupe Talmeric", "Groupe Talmeric"),
    ("Talmeric SAS", "Groupe Talmeric"),
    ("Talmeric", "Groupe Talmeric"),
    ("KELBRUN MARINE", "Kelbrun Marine"),
    ("Quenby", "Quenby Harcourt"),
    ("quenby", "Quenby Harcourt"),
    ("Sandriac", "Sandriac Conseil"),
    ("QVN", "QVN"),
    ("Falquerol & Bres", "Falquerol & Brès"),
    ("Escarnel Industries", "Groupe Escarnel"),  # known limit: legal words are removed, so the names are equal
]
QUESTIONS = [
    ("Oskerban", ["Oskervan"]),
    ("Brumavelle", ["Brumavel"]),
    ("Tirolane", ["Tirovane"]),
    ("Pellovar", ["Pellovar Cosmétiques"]),
    ("Kelbrun", ["Kelbrun Marine"]),
    ("Vassimont Avocats", ["Vassimont Lorieux Avocats"]),
    ("Orvanche Plastique", ["Orvanche Textile"]),
    ("Quenby Industries", ["Quenby Harcourt"]),  # a removed legal word does not make it the alias
    ("Groupe Quenby", ["Quenby Harcourt"]),
    ("Avocats", ["Harcival Avocats", "Vassimont Lorieux Avocats"]),
]
UNKNOWN = ["Rivandel Voiles", "Pelovard", "Oscar Vane", "QVM", "", "Groupe SAS"]


@pytest.mark.parametrize("mention, record", PROVEN)
def test_a_name_or_an_alias_is_a_proof(mention, record):
    found = match(mention, COMPANIES)
    assert (found.status, found.names) == (CERTAIN, [record])


@pytest.mark.parametrize("mention, records", QUESTIONS)
def test_a_look_alike_is_a_question(mention, records):
    found = match(mention, COMPANIES)
    assert (found.status, sorted(found.names)) == (CANDIDATE, records)


@pytest.mark.parametrize("mention, record", [("Tirovanne", "Tirovane"), ("Qenby Harcourt", "Quenby Harcourt")])
def test_even_a_near_identical_name_is_only_a_question(mention, record):
    found = match(mention, COMPANIES)
    assert found.score >= NEAR_IDENTICAL
    assert (found.status, found.names) == (CANDIDATE, [record])


@pytest.mark.parametrize("mention", UNKNOWN)
def test_anything_else_is_unknown(mention):
    assert match(mention, COMPANIES).status == NEW


def test_every_company_is_certain_on_itself_only():
    for company in COMPANIES:
        found = match(company.name, COMPANIES)
        assert (found.status, found.names) == (CERTAIN, [company.name])


def test_two_records_proven_at_once_are_a_question():
    found = match("Talmeric", [Known("Groupe Talmeric"), Known("Talmeric SAS")])
    assert (found.status, sorted(found.names)) == (CANDIDATE, ["Groupe Talmeric", "Talmeric SAS"])


def test_a_short_word_is_matched_by_equality_or_alias_only():
    assert match("Lun", [Known("Lune")]).status == NEW  # similarity 86, but three letters
    assert match("Lunes", [Known("Lune")]).status == CANDIDATE
    assert match("KD", [Known("KD Papiers", ("KD",))]).status == CERTAIN


def test_candidates_come_best_first():
    scores = [m.score for m in match("Marine", COMPANIES).matches]
    assert len(scores) > 1 and scores == sorted(scores, reverse=True)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Talmeric S.A.S.", "talmeric"),
        ("Sté Talmeric SARL", "talmeric"),
        ("Falquerol & Brès", "falquerol bres"),
        ("  Tirovane   SA  ", "tirovane"),
        ("Cœur de Brume", "coeur de brume"),
        ("Groupement Sartel", "groupement sartel"),  # whole words only
        ("Orvanche Industrie", "orvanche industrie"),  # only the plural is a filler word
        ("Groupe", "groupe"),  # never empty by accident
        (None, ""),
    ],
)
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected


def test_an_account_key_needs_a_name():
    assert account_key("Groupe Talmeric") == account_key("TALMERIC SAS") == "talmeric"
    with pytest.raises(ValueError):
        account_key(" && ")


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Sixte Talmeric <Sixte@Groupe-Talmeric.example>", "groupe-talmeric.example"),
        ("mailto:contact@tirovane.example", "tirovane.example"),
        ("https://www.oskervan.example:443/contact?x=1", "oskervan.example"),
        ("shop.oskervan.example", "shop.oskervan.example"),  # never cut to the registered domain
        ("mail.gmail.com", "mail.gmail.com"),  # excluded hosts are compared by equality
        ("not an address", None),
        ("x@localhost", None),
        (None, None),
    ],
)
def test_mail_host(raw, expected):
    assert mail_host(raw) == expected


def test_a_public_or_staff_mail_host_identifies_no_company():
    assert {mail_host(f"someone@{host}") for host in PUBLIC_MAIL_HOSTS | STAFF_DOMAINS} == {None}


@pytest.mark.parametrize(
    "first, last, email, company, expected",
    [
        ("Sixte", "Talmeric", " Sixte@Talmeric.Example ", "x", "sixte@talmeric.example"),
        ("Léonie", "Bastérac", None, "Groupe Talmeric", "l basterac|talmeric"),
        ("Marie-Zélie", "Le Trévadec", "", "Oskervan SAS", "m le trevadec|oskervan"),
        ("Ana", "Sá", None, "Tirovane", "a sa|tirovane"),  # a last name equal to a legal form survives
        (None, "Bastérac", None, "Tirovane", "basterac|tirovane"),
        ("Ana", "Bastérac", "n/a", "Tirovane", "a basterac|tirovane"),
    ],
)
def test_contact_key(first, last, email, company, expected):
    assert contact_key(first, last, email, company) == expected


def test_a_contact_key_needs_an_address_or_a_last_name():
    with pytest.raises(ValueError):
        contact_key("Ana", "", None, "Tirovane")
