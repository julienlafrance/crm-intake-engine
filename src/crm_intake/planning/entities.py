"""Names first: link the certain ones, ask about the uncertain ones, propose the unknown ones."""

from __future__ import annotations

from datetime import date

from ..config import ORGANISATION_NAMES
from ..resolution import CANDIDATE, CERTAIN, NEW, account_key, contact_key, mail_host
from ..text import plain
from .companies import is_sender
from .context import Context
from .model import Found, Proposal

MAX_QUESTIONS = 3  # per name


def plan_entities(ctx: Context) -> None:
    for entity in ctx.extraction["entities"]:
        reason = _never_an_entity(ctx, entity)
        if reason:
            ctx.plan.ignore("entity", entity["name"], reason, entity["quote"])
        elif ctx.source.sender and is_sender(entity, ctx.source.sender):
            _plan_sender(ctx, {**entity, "email": ctx.source.sender["email"]})
        elif entity["type"] == "person":
            _plan_person(ctx, entity)
        else:
            _plan_company(ctx, entity)
    for proposal in ctx.new_companies.all():  # a company named only as someone's employer
        if proposal not in ctx.plan.proposals and proposal.values["contacts"]:
            ctx.propose(proposal)


def record_meetings(ctx: Context) -> None:
    """Move the last contact of the people met. Being mentioned is not being met."""
    for person in ctx.source.met:
        same_address = [
            c for c in ctx.crm.contacts if person["email"] and (c.get("email") or "").lower() == person["email"]
        ]
        found = same_address or ctx.names.namesakes(person.get("name"))
        if len(found) == 1:
            _met(ctx, found[0])
            ctx.plan.link_contacts[found[0]["name"]] = found[0]["id"]
        else:
            why = "several records" if found else "no record"
            ctx.plan.ignore("person", f"met: {person.get('name')}", f"{why}, last contact unchanged")


def _never_an_entity(ctx: Context, entity: dict) -> str | None:
    name = plain(entity["name"])
    if name in ORGANISATION_NAMES or name in {plain(m["name"]) for m in ctx.crm.members}:
        return "the organisation itself or a member of the team"
    source = ctx.source
    if entity["type"] == "person" and (
        name in {plain(n) for n in source.excluded_names}
        or (entity.get("email") or "").lower() in source.excluded_emails
    ):
        return "a colleague or a service address, never a contact"
    return None


def _met(ctx: Context, contact: dict) -> None:
    old = contact.get("last_contact")
    if old is None or date.fromisoformat(old) < ctx.source.anchor:
        new = ctx.source.anchor.isoformat()
        ctx.plan.last_contact.append({"id": contact["id"], "name": contact["name"], "old": old, "new": new})


def _link_contact(ctx: Context, contact: dict) -> None:
    ctx.plan.link_contacts[contact["name"]] = contact["id"]
    account = ctx.crm.account_of(contact)
    if account:
        ctx.plan.link_accounts[account["name"]] = account["id"]


def _employer_name(ctx: Context, contact: dict) -> str:
    return (ctx.crm.account_of(contact) or {}).get("name", "no company")


# --- The sender of a mail --------------------------------------------------------------------------------


def _plan_sender(ctx: Context, entity: dict) -> None:
    """The one person whose address is a fact: known, or proposed with address, phone and signature."""
    sender = ctx.source.sender
    employer = _sender_employer(ctx, entity)
    known = [c for c in ctx.crm.contacts if (c.get("email") or "").lower() == sender["email"]]
    if not known:
        namesakes = ctx.names.namesakes(entity["name"])
        if employer.status == CERTAIN:  # the same name in the same company: the same person, a new address
            known = [c for c in namesakes if c.get("account_id") == employer.record["id"]]
        elif namesakes:
            _ask_same_sender(ctx, entity, namesakes)
            return
    if known:
        _link_contact(ctx, known[0])
        _met(ctx, known[0])
        ctx.plan.mail_tasks.append(
            {"contact_id": known[0]["id"], "account_id": known[0].get("account_id"), **_mail_of(ctx)}
        )
    else:
        _propose_sender(ctx, entity, employer)


def _mail_of(ctx: Context) -> dict:
    return {
        "subject": ctx.source.sender["subject"] or ctx.source.title,
        "date": ctx.source.anchor.isoformat(),
    }


def _sender_employer(ctx: Context, entity: dict) -> Found:
    found = ctx.names.company(entity["company"]) if entity.get("company") else Found(NEW)
    if found.status != CERTAIN:
        host = mail_host(ctx.source.sender["email"])
        same_host = [a for a in ctx.crm.accounts if host and (a.get("mail_host") or "").lower() == host]
        if len(same_host) == 1:
            return Found(CERTAIN, same_host)
    return found


def _ask_same_sender(ctx: Context, entity: dict, namesakes: list[dict]) -> None:
    for contact in namesakes[:MAX_QUESTIONS]:
        text = (
            f"{ctx.source.label}: same person? The sender {entity['name']} ({entity['email']}) has the name of "
            f"{contact['name']} ({_employer_name(ctx, contact)}, {contact.get('email') or 'no address'}): link the "
            "mail to this record? No contact is created."
        )
        ctx.propose(_link_to_contact(ctx, contact, text, entity["quote"]))
    ctx.wait_for_creation(entity["name"])


def _propose_sender(ctx: Context, entity: dict, employer: Found) -> None:
    contact = {
        **_contact_values(entity),
        "last_contact": ctx.source.anchor.isoformat(),
        "mail": _mail_of(ctx),
    }
    if employer.status == CERTAIN:
        _propose_contact(ctx, entity, contact, employer.record)
    elif entity.get("company") in ctx.new_companies:
        ctx.new_companies.proposal(entity["company"]).values["contacts"].append(contact)
    else:
        why = "sender without a known company: a contact is never created without one"
        ctx.plan.ignore("person", entity["name"], why, entity["quote"])
    ctx.wait_for_creation(entity["name"])


# --- People ----------------------------------------------------------------------------------------------


def _plan_person(ctx: Context, entity: dict) -> None:
    name = entity["name"]
    found = ctx.names.person(name, entity.get("company"))
    if found.status == CERTAIN:
        _link_contact(ctx, found.record)
    elif _ask_suggested_contact(ctx, entity):
        if found.status == NEW:  # known, but misheard: asked about, never created
            ctx.wait_for_creation(name)
    elif found.status == CANDIDATE:
        _ask_same_person(ctx, entity, found)
    else:
        _propose_person(ctx, entity)


def _ask_same_person(ctx: Context, entity: dict, found: Found) -> None:
    unsaid = plain(entity["name"]) in ctx.names.unsaid
    several = f"{len(found.records)} records have this name"
    reason = "a record's name, not said in the source" if unsaid else found.reason or several
    for contact in found.records[:MAX_QUESTIONS]:
        text = (
            f"{ctx.source.label}: link the note to {contact['name']} ({_employer_name(ctx, contact)})? "
            f'"{entity["name"]}": {reason}.'
        )
        ctx.propose(_uncertain(_link_to_contact(ctx, contact, text, entity["quote"]), reason, entity))


def _propose_person(ctx: Context, entity: dict) -> None:
    name, company = entity["name"], entity.get("company")
    full_name = len(name.split()) >= 2
    if full_name and company in ctx.new_companies:
        ctx.new_companies.proposal(company).values["contacts"].append(_contact_values(entity))
    else:
        account = _certain_employer(ctx, company)
        if account and full_name:
            _propose_contact(ctx, entity, _contact_values(entity), account)
        else:
            ctx.plan.ignore(
                "person",
                name,
                "unknown; a contact is proposed only with a full name and a company recognised with certainty",
                entity["quote"],
            )
    ctx.wait_for_creation(name)


def _certain_employer(ctx: Context, company: str | None) -> dict | None:
    if not company:
        return None
    if plain(company) in ctx.names.by_registry_number:
        return ctx.names.by_registry_number[plain(company)]
    found = ctx.names.company(company)
    return found.record if found.status == CERTAIN else None


def _contact_values(entity: dict) -> dict:
    first, _, last = " ".join(entity["name"].split()).partition(" ")
    if not last:
        first, last = "", first
    return {
        "first_name": first,
        "last_name": last,
        "role": entity.get("role"),
        "email": entity.get("email"),
        "phone": entity.get("phone"),
        "quote": entity["quote"],
    }


def _propose_contact(ctx: Context, entity: dict, contact: dict, account: dict) -> None:
    key = contact_key(contact["first_name"], contact["last_name"], contact["email"], account["name"])
    details = [d for d in (contact["role"], contact["email"], contact["phone"]) if d]
    values = {k: v for k, v in contact.items() if k != "quote"}
    ctx.propose(
        Proposal(
            "create_contact",
            ctx.key("create_contact", key),
            f"{ctx.source.label}: create the contact {entity['name']} at {account['name']}"
            + (f" ({', '.join(details)})" if details else ""),
            {**values, "account_id": account["id"], "account": account["name"]},
            entity["quote"],
            target=entity["name"],
            account_id=account["id"],
        )
    )


# --- Companies -------------------------------------------------------------------------------------------


def _plan_company(ctx: Context, entity: dict) -> None:
    name = entity["name"]
    found = ctx.names.company(name)
    if plain(name) in ctx.names.by_registry_number:
        found = Found(CERTAIN, [ctx.names.by_registry_number[plain(name)]])
    if found.status == CERTAIN:
        if "prospect" in (entity["type"], found.record.get("kind")):
            ctx.plan.link_accounts[found.record["name"]] = found.record["id"]
    elif _ask_suggested_company(ctx, entity):
        pass
    elif found.status == CANDIDATE:
        _ask_same_company(ctx, entity, found)
    elif name in ctx.new_companies:
        proposal = ctx.new_companies.proposal(name)
        if proposal not in ctx.plan.proposals:
            ctx.propose(proposal)
        ctx.wait_for_creation(name)
    else:
        looked = ctx.registry.get(name)
        why = looked.reason() if looked else "company registry not consulted, creation not proposed"
        ctx.plan.ignore("entity", name, f"unknown to the CRM; {why}", entity["quote"])


def _ask_same_company(ctx: Context, entity: dict, found: Found) -> None:
    unsaid = plain(entity["name"]) in ctx.names.unsaid
    for candidate in found.matches[:MAX_QUESTIONS]:
        account = candidate.known.record
        reason = "a record's name, not said in the source" if unsaid else candidate.reason
        proposal = Proposal(
            "link_note",
            ctx.key("link_note", account_key(account["name"])),
            f'{ctx.source.label}: is "{entity["name"]}" {account["name"]}? Link the note to it? ({reason}).',
            {"account_id": account["id"], "score": round(candidate.score, 1)},
            entity["quote"],
            target=account["name"],
            account_id=account["id"],
        )
        ctx.propose(_uncertain(proposal, reason, entity))
        ctx.questions.ask(proposal, entity)


# --- Records the agent recognised behind a name it could not prove -----------------------------------------


def _ask_suggested_company(ctx: Context, entity: dict) -> bool:
    """Turn the agent's guess into a question. True when the entity needs nothing more."""
    suggestion = ctx.suggestions.get(entity["name"])
    if not suggestion or suggestion["kind"] != "company":
        return False
    account = next((a for a in ctx.crm.accounts if a["name"] == suggestion["record"]), None)
    if account is None:
        return False
    if "prospect" not in (account.get("kind"), entity["type"]):
        why = f"recognised by the agent as {account['name']}, a partner: no question is asked about a partner's name"
        ctx.plan.ignore("entity", entity["name"], why, entity["quote"])
        return True
    key = ctx.key("link_note", account_key(account["name"]))
    if not ctx.proposed(key):
        proposal = Proposal(
            "link_note",
            key,
            f'{ctx.source.label}: is "{entity["name"]}" {account["name"]}? Link the note to it?',
            {"account_id": account["id"], "suggestion": suggestion},
            entity["quote"],
            target=account["name"],
            account_id=account["id"],
        )
        ctx.propose(_suggested(proposal, suggestion))
        ctx.questions.ask(proposal, entity)
    return True


def _ask_suggested_contact(ctx: Context, entity: dict) -> bool:
    suggestion = ctx.suggestions.get(entity["name"])
    if not suggestion or suggestion["kind"] != "person":
        return False
    contact = next((c for c in ctx.crm.contacts if c["name"] == suggestion["record"]), None)
    if contact is None:
        return False
    text = (
        f'{ctx.source.label}: is "{entity["name"]}" {contact["name"]} ({_employer_name(ctx, contact)})? '
        "Link the note to this record?"
    )
    proposal = _link_to_contact(ctx, contact, text, entity["quote"])
    if not ctx.proposed(proposal.key):
        proposal.values["suggestion"] = suggestion
        ctx.propose(_suggested(proposal, suggestion))
    return True


def _link_to_contact(ctx: Context, contact: dict, text: str, quote: str) -> Proposal:
    return Proposal(
        "link_note",
        ctx.key("link_note", f"contact:{contact['id']}"),
        text,
        {"contact_id": contact["id"]},
        quote,
        target=contact["name"],
        contact_id=contact["id"],
    )


def _suggested(proposal: Proposal, suggestion: dict) -> Proposal:
    proposal.level = suggestion["level"]
    proposal.justification = suggestion["justification"]
    proposal.failed_checks = list(suggestion["failed_checks"])
    return proposal


def _uncertain(proposal: Proposal, reason: str, entity: dict) -> Proposal:
    proposal.level = "uncertain"
    proposal.justification = f"The names look alike ({reason})."
    if entity.get("justification"):
        proposal.justification += f" Agent: {entity['justification']}"
    return proposal
