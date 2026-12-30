""" "Is this the same company?" and what waits for the answer.

When a name is not proven, what the source says about it is neither written nor lost: its facts, stage and
commitments wait inside the question. If a person confirms, `replay` treats them as if the name had been
recognised at once; if not, nothing is written.
"""

from __future__ import annotations

from ..resolution import CERTAIN
from ..sources import Source, source_link
from ..text import plain, plural
from .model import Proposal, Snapshot
from .names import Names
from .wording import STAGE_LABELS

UNCERTAIN, AMBIGUOUS, UNKNOWN = "uncertain", "ambiguous", "unknown"


class Questions:
    def __init__(self, source: Source, names: Names, crm: Snapshot):
        self.source, self.names, self.crm = source, names, crm
        self._waiting: dict[str, list[Proposal]] = {}

    def ask(self, proposal: Proposal, entity: dict) -> None:
        proposal.values["waiting"] = {
            "mention": entity["name"],
            "entity": entity,
            "facts": [],
            "stages": [],
            "commitments": [],
            "title": self.source.title,
            "origin": self.source.origin,
            "anchor": self.source.anchor.isoformat(),
        }
        self._waiting.setdefault(plain(entity["name"]), []).append(proposal)

    def asked_about(self, name: str | None) -> bool:
        return name is not None and plain(name) in self._waiting

    def hold(self, name: str, kind: str, element: dict) -> None:
        """Attach a statement to every question asked about this name."""
        link = source_link(self.source, element["quote"])
        element = {**element, "link": {"url": link.url, "spoken_at": link.spoken_at}}
        for proposal in self._waiting[plain(name)]:
            proposal.values["waiting"][kind].append(element)

    def holder(self, mention: str) -> str | None:
        """The entity a statement follows when the name it cites proves nothing.

        Its own question if there is one; else the entity the source names for the same record: certain when that
        name was said, waiting when it is asked about. None: the statement is dropped.
        """
        if self.asked_about(mention):
            return mention
        record = self.names.record_form(mention)
        same = {
            e["name"]
            for e in self.names.entities
            if plain(e["name"]) != plain(mention)
            and (plain(e.get("crm_record")) == record or self.names.record_form(e["name"]) == record)
        }
        certain = {name for name in same if any(self.names.subject(name))}
        if len(certain) == 1:
            return certain.pop()
        asked = {name for name in same if self.asked_about(name)}
        return asked.pop() if len(asked) == 1 else None

    def settle(self, element: dict, person_is_enough: bool = False) -> tuple[dict, dict | None, dict | None]:
        """(statement, account, contact): the statement moved, if needed, to the certain name of its record."""
        account, contact = self.names.subject(element["entity"])
        if self._settled(account, contact, person_is_enough):
            return element, account, contact
        holder = self.holder(element["entity"])
        if holder is not None and not self.asked_about(holder):
            element = {**element, "entity": holder}
            account, contact = self.names.subject(holder)
        return element, account, contact

    @staticmethod
    def _settled(account: dict | None, contact: dict | None, person_is_enough: bool) -> bool:
        return account is not None or (person_is_enough and contact is not None)

    def linked_company(self, name: str) -> tuple[str, str | None]:
        """The other company of a fact (the bank of a mandate, a competing bidder): (how sure, record name)."""
        found = self.names.company(name)
        if found.status == CERTAIN:
            return CERTAIN, found.record["name"]
        holder = self.holder(name)
        if holder is not None and not self.asked_about(holder):
            account, _ = self.names.subject(holder)
            if account is not None:
                return CERTAIN, account["name"]
        known = {a["name"] for a in self.crm.accounts}
        designated = {
            e["crm_record"]
            for e in self.names.entities
            if e.get("crm_record") in known and plain(e["name"]) == plain(name)
        }
        if len(designated) == 1:
            return UNCERTAIN, designated.pop()
        if len(found.records) == 1:
            return UNCERTAIN, found.record["name"]
        return (AMBIGUOUS, None) if found.records else (UNKNOWN, None)

    def finish(self) -> None:
        """Say in each question what an approval would bring; drop the empty envelopes."""
        for proposal in [p for proposals in self._waiting.values() for p in proposals]:
            waiting = proposal.values["waiting"]
            consequences = _consequences(waiting)
            if consequences:
                proposal.text += f" If yes: {', '.join(consequences)}."
            else:
                del proposal.values["waiting"]


def _consequences(waiting: dict) -> list[str]:
    unsure = sorted(
        {
            f'"{f["linked_entity"]}" understood as {f["linked_record"]}'
            for f in waiting["facts"]
            if f.get("linked_to_confirm")
        }
    )
    said = []
    if waiting["facts"]:
        details = f" ({', '.join(unsure)})" if unsure else ""
        said.append(plural(len(waiting["facts"]), "fact") + " replayed" + details)
    said += [f"stage {STAGE_LABELS[s['stage']]} proposed" for s in waiting["stages"]]
    if waiting["commitments"]:
        said.append(plural(len(waiting["commitments"]), "task") + " proposed")
    return said
