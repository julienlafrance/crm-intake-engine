"""The fund is invented, and nothing in it can reach a real person or company."""

import re

import pytest

import dataset
from crm_intake.resolution import account_key

from .helpers import loaded_crm

# The six roots the French national numbering plan (Arcep) reserves for works of fiction.
FICTION = ("01 99 00", "02 61 91", "03 53 01", "04 65 71", "05 36 49", "06 39 98")
FILES = sorted(p for p in dataset.HERE.rglob("*") if p.suffix in (".json", ".md"))


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_phones_and_domains_are_reserved_for_fiction(path):
    text = path.read_text(encoding="utf-8")
    phones = re.findall(r"\b0\d(?: \d\d){4}\b", text)
    assert [p for p in phones if not p.startswith(FICTION)] == []
    hosts = re.findall(r"(?:@|https?://)([\w.-]+)", text)
    assert [h for h in hosts if not h.rstrip(".").endswith(".example")] == []


def test_registry_numbers_cannot_be_real():
    """A real number passes the Luhn check; these fail it."""

    def luhn(number):
        return sum(sum(divmod(int(d) * (1 + i % 2), 10)) for i, d in enumerate(reversed(number))) % 10 == 0

    assert luhn("18") and not luhn("19")  # the check itself works
    assert [e["siren"] for e in dataset.read("registry") if luhn(e["siren"])] == []


def test_records_have_distinct_keys():
    crm = loaded_crm()
    accounts = [account_key(a["name"]) for a in crm.find("account")]
    assert len(accounts) == len(set(accounts)) == 22
    assert len({c["key"] for c in crm.find("contact")}) == len(crm.find("contact")) == 14
