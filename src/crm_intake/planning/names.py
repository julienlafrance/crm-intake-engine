"""Who is this name? The only place where a name becomes a certain record.

Two proofs are needed: the name equals the record's name or alias (`resolution`), and the source actually says
it. An agent that misheard "Oskerban" may still write "Oskervan" in its answer: a record name that was never said
proves nothing and becomes a question.
"""

from __future__ import annotations

from ..resolution import CANDIDATE, CERTAIN, NEW, match
from ..sources import Source
from ..text import plain, words
from .model import Found, Snapshot


class Names:
    def __init__(self, source: Source, extraction: dict, crm: Snapshot):
        self.crm = crm
        self.entities = extraction["entities"]
        self.unsaid: set[str] = set()  # names that equal a record but are not in the source
        self.by_registry_number: dict[str, dict] = {}  # name -> account the registry proves
        self._said = f" {words(source.text)} "
        self._contacts: dict[str, list[dict]] = {}
        for contact in crm.contacts:
            self._contacts.setdefault(plain(contact["name"]), []).append(contact)

    def said(self, name: str) -> bool:
        form = words(name)
        return bool(form) and f" {form} " in self._said

    def namesakes(self, name: str) -> list[dict]:
        return self._contacts.get(plain(name), [])

    def company(self, mention: str) -> Found:
        resolution = match(mention, self.crm.companies)
        status = self._proven(mention, resolution.status)
        return Found(status, resolution.records, resolution.matches)

    def person(self, name: str, company: str | None) -> Found:
        """A full name proves a contact, unless the source places the person in another company.

        A first name proves one only within a company that is itself proven.
        """
        found = self.namesakes(name)
        full_name = bool(found)
        if not found and len(name.split()) == 1:
            found = [c for c in self.crm.contacts if plain(c.get("first_name")) == plain(name)]
        employer = self.company(company) if company else Found(NEW)
        if employer.status == CERTAIN:
            colleagues = [c for c in found if c.get("account_id") == employer.record["id"]]
            if len(colleagues) == 1:
                return Found(self._proven(name, CERTAIN), colleagues)
            if colleagues or not full_name:
                return Found(CANDIDATE if colleagues else NEW, colleagues)
            return Found(CANDIDATE, found, reason=f"the source places this person at {employer.record['name']}")
        if len(found) == 1 and not full_name:
            return Found(CANDIDATE, found, reason="a first name alone")
        return Found(self._proven(name, CERTAIN if len(found) == 1 else CANDIDATE if found else NEW), found)

    def subject(self, mention: str) -> tuple[dict | None, dict | None]:
        """The certain (account, contact) a statement is about, else (None, None)."""
        if plain(mention) in self.by_registry_number:
            return self.by_registry_number[plain(mention)], None
        for entity in self.entities:
            if entity["name"] == mention and entity["type"] == "person":
                return self._person_subject(self.person(mention, entity.get("company")))
        company = self.company(mention)
        if company.status == CERTAIN:
            return company.record, None
        return self._person_subject(self.person(mention, None))

    def record_form(self, mention: str) -> str:
        """The name of the one record a mention equals, said or not; else the mention itself."""
        resolution = match(mention, self.crm.companies)
        return plain(resolution.names[0] if resolution.status == CERTAIN else mention)

    def _proven(self, name: str, status: str) -> str:
        if status == CERTAIN and not self.said(name):
            self.unsaid.add(plain(name))
            return CANDIDATE
        return status

    def _person_subject(self, found: Found) -> tuple[dict | None, dict | None]:
        if found.status != CERTAIN:
            return None, None
        return self.crm.account_of(found.record), found.record
