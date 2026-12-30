"""Companies the CRM does not know: checked in the registry, proposed with their people and facts."""

from __future__ import annotations

from collections.abc import Collection

from ..config import ORGANISATION_NAMES
from ..extraction import check_quotes
from ..keys import proposal_key
from ..registry import FOUND, Lookup
from ..resolution import NEW, account_key, mail_host, match
from ..sources import Source
from ..text import plain, plural
from .model import Plan, Proposal, Snapshot
from .names import Names
from .wording import SUBTYPE_LABELS


def companies_to_check(source: Source, extraction: dict, crm: Snapshot, suggested: Collection[str] = ()) -> list[str]:
    """The names to look up in the registry before `plan()`, which itself reads nothing."""
    kept, _ = check_quotes(extraction, source.text)
    return list(dict.fromkeys(e["name"] for e in unknown_companies(kept, crm, suggested)))


def unknown_companies(extraction: dict, crm: Snapshot, suggested: Collection[str] = ()) -> list[dict]:
    """The companies named in a source, employers included, that look like no record of the CRM."""
    companies = [e for e in extraction["entities"] if e["type"] != "person"]
    named = {plain(e["name"]) for e in companies}
    for person in (e for e in extraction["entities"] if e["type"] == "person"):
        employer = (person.get("company") or "").strip()
        if employer and plain(employer) not in named:
            named.add(plain(employer))
            companies.append({"name": employer, "type": "unknown", "quote": person["quote"]})
    not_companies = ORGANISATION_NAMES | {plain(m["name"]) for m in crm.members}
    return [
        e
        for e in companies
        if plain(e["name"]) not in not_companies
        and e["name"] not in suggested
        and match(e["name"], crm.companies).status == NEW
    ]


class NewCompanies:
    """The creations one source proposes. Each carries its people and facts, approved or rejected as a whole."""

    def __init__(self, source: Source, plan: Plan):
        self.source, self.plan = source, plan
        self._proposals: dict[str, tuple[Proposal, Lookup | None]] = {}

    def __contains__(self, name: str | None) -> bool:
        return bool(name) and plain(name) in self._proposals

    def proposal(self, name: str) -> Proposal:
        return self._proposals[plain(name)][0]

    def all(self) -> list[Proposal]:
        return [proposal for proposal, _ in self._proposals.values()]

    def about(self, mention: str, entities: list[dict]) -> Proposal | None:
        """The creation a fact belongs to: the company itself, or the employer of the person named."""
        if mention in self:
            return self.proposal(mention)
        for entity in entities:
            if entity["name"] == mention and entity["type"] == "person" and entity.get("company") in self:
                return self.proposal(entity["company"])
        return None

    def propose_from_registry(self, entity: dict, found: Lookup) -> None:
        kind = "prospect" if entity["type"] == "prospect" else "partner"
        subtype = entity["type"] if entity["type"] in SUBTYPE_LABELS else "other"
        self._add(entity["name"], kind, None if kind == "prospect" else subtype, entity["quote"], lookup=found)
        self.plan.registry.append(f'"{entity["name"]}": {found.summary()}; creation proposed')

    def propose_from_sender(self, company: str, host: str | None, quote: str, looked: Lookup | None) -> None:
        """The sender's company, absent from the registry (foreign, or a trade name).

        Two clues agree, the signature and the address, and a contact needs a company: it is proposed with the
        sender, and says that the registry does not know it.
        """
        self._add(company, "partner", "other", quote, host=host)
        reason = looked.reason() if looked else "company registry not consulted"
        self.plan.registry.append(f'"{company}": {reason}; proposed all the same, as the company of the sender')

    def _add(
        self,
        name: str,
        kind: str,
        subtype: str | None,
        quote: str,
        lookup: Lookup | None = None,
        host: str | None = None,
    ) -> None:
        values = {
            "name": name,
            "kind": kind,
            "subtype": subtype,
            "registry": lookup.entry if lookup else None,
            "mail_host": host,
            "facts": [],
            "contacts": [],
        }
        key = proposal_key(self.source.identity, "create_account", account_key(name))
        proposal = Proposal("create_account", key, "", values, quote, target=name)
        self._proposals[plain(name)] = (proposal, lookup)

    def finish(self) -> None:
        """The readable text, once the people and facts of each company are known."""
        for proposal, lookup in self._proposals.values():
            values = proposal.values
            what = "prospect" if values["kind"] == "prospect" else f"partner, {SUBTYPE_LABELS[values['subtype']]}"
            if lookup:
                origin = f"found in the company registry: {lookup.summary()}"
            else:
                origin = "absent from the company registry"
                origin += f", mail domain {values['mail_host']}" if values["mail_host"] else ""
            carried = [plural(len(values["facts"]), "fact")] if values["facts"] else []
            carried += [f"contact {c['first_name']} {c['last_name']}".strip() for c in values["contacts"]]
            proposal.text = f"{self.source.label}: create the account {values['name']} ({what}), {origin}"
            proposal.text += f"; with {', '.join(carried)}" if carried else ""


def propose_new_companies(
    source: Source,
    extraction: dict,
    crm: Snapshot,
    names: Names,
    plan: Plan,
    registry: dict[str, Lookup],
    suggested: Collection[str],
) -> NewCompanies:
    """Prepare the creations: a company found once in the registry, or the company of a mail's sender.

    Records on the way what the registry answered (`plan`) and the names it proves (`names`).
    """
    new = NewCompanies(source, plan)
    for entity in unknown_companies(extraction, crm, suggested):
        name, found = entity["name"], registry.get(entity["name"])
        if found is None or found.status != FOUND or name in new:
            continue
        number = found.entry["number"]
        same = next((a for a in crm.accounts if a.get("registry_number") == number), None)
        if same:
            names.by_registry_number[plain(name)] = same
            plan.registry.append(f'"{name}": {found.summary()}; already in the CRM as {same["name"]}')
        else:
            new.propose_from_registry(entity, found)
    _propose_sender_company(source, extraction, crm, names, registry, new)
    return new


def _propose_sender_company(
    source: Source,
    extraction: dict,
    crm: Snapshot,
    names: Names,
    registry: dict[str, Lookup],
    new: NewCompanies,
) -> None:
    sender = source.sender
    if not sender:
        return
    entity = next((e for e in extraction["entities"] if is_sender(e, sender)), {})
    company = (entity.get("company") or "").strip()
    host = mail_host(sender["email"])
    if (
        not company
        or company in new
        or plain(company) in names.by_registry_number
        or any(host and (a.get("mail_host") or "").lower() == host for a in crm.accounts)
        or plain(company) in ORGANISATION_NAMES
        or match(company, crm.companies).status != NEW
    ):
        return
    new.propose_from_sender(company, host, entity["quote"], registry.get(company))


def is_sender(entity: dict, sender: dict) -> bool:
    return entity["type"] == "person" and (
        (entity.get("email") or "").lower() == sender["email"] or plain(entity["name"]) == plain(sender["name"])
    )
