"""Write a plan: the note and its links, last contacts, facts, then the proposals. Decides nothing."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field

from .activity import log_mail
from .crm import Crm, DuplicateError
from .planning import Plan, Proposal, Snapshot
from .resolution import account_key
from .sources import Source, SourceLink, source_link
from .sources.model import MEETING_WORDS
from .text import plain

MAX_LABEL = 255


@dataclass
class Written:
    """What `execute()` did. Proposals are named by their key."""

    note_id: str | None = None
    proposals: dict[str, str] = field(default_factory=dict)  # key -> record id
    already_proposed: list[str] = field(default_factory=list)  # by an earlier version of the source
    proposed_elsewhere: dict[str, str] = field(default_factory=dict)  # key -> pending proposal of another source
    obsolete: list[str] = field(default_factory=list)


def execute(
    crm: Crm,
    source: Source,
    plan: Plan,
    snapshot: Snapshot,
    note_id: str | None,
    on_note: Callable[[str], None] = lambda _: None,
) -> Written:
    """note_id: the note of an earlier version or attempt, rewritten rather than duplicated.

    on_note is called with the id of a new note as soon as it exists.
    """
    title = note_title(source, plan, snapshot)
    if note_id is None and not plan.empty:
        note_id = crm.create("note", {"title": title, "body": source.body_html})
        on_note(note_id)
    elif note_id:
        crm.update("note", note_id, {"body": source.body_html})
    written = Written(note_id=note_id)
    for record_id in [*plan.link_accounts.values(), *plan.link_contacts.values()]:
        link_note(crm, note_id, record_id)
    for contact in plan.last_contact:
        crm.update("contact", contact["id"], {"last_contact": contact["new"]})
    for mail in plan.mail_tasks:
        log_mail(crm, mail["contact_id"], mail["account_id"], mail, written.note_id)
    write_facts(crm, plan, source.anchor.isoformat(), written.note_id)
    for proposal in plan.proposals:
        cite_note(proposal, source, title)
        _write_proposal(crm, source, proposal, written)
    _retire_vanished(crm, source, plan, written)
    return written


def link_note(crm: Crm, note_id: str, record_id: str) -> bool:
    """True when the link is new."""
    if crm.find("note_link", note_id=note_id, record_id=record_id):
        return False
    crm.create("note_link", {"note_id": note_id, "record_id": record_id})
    return True


def write_facts(crm: Crm, plan: Plan, day: str, note_id: str | None) -> None:
    for fact in plan.facts_confirm:
        evidence = {k: fact[k] for k in ("quote", "source_url", "spoken_at")}  # the latest one, with its note
        crm.update("fact", fact["id"], {"last_confirmed": day, "note_id": note_id, **evidence})
    for fact in plan.facts_create:
        fields = {k: v for k, v in fact.items() if k != "key"} | {"note_id": note_id}
        if fact.get("key"):
            crm.upsert("fact", "key", fact["key"], fields)
        else:
            crm.create("fact", fields)


# --- Proposals -------------------------------------------------------------------------------------------


def proposal_record(proposal: Proposal, source: Source, note_id: str | None, link: SourceLink) -> dict:
    return {
        "kind": proposal.kind,
        "status": "pending",
        "key": proposal.key,
        "text": proposal.text,
        "quote": proposal.quote,
        "level": proposal.level,
        "checks": "\n".join(verification_lines(proposal)) or None,
        "plan": json.dumps(
            {
                "kind": proposal.kind,
                "target": proposal.target,
                "values": proposal.values,
                "source": source.identity,
                "source_label": source.label,
            },
            ensure_ascii=False,
        ),
        "source_key": source.identity,
        "source_label": source.label[:MAX_LABEL],
        "source_url": link.url,
        "spoken_at": link.spoken_at,
        "note_id": note_id,
        "account_id": proposal.account_id,
        "contact_id": proposal.contact_id,
        "owner_id": proposal.owner_id,
    }


def verification_lines(proposal: Proposal) -> list[str]:
    """What the agent read to conclude, then the mechanical checks: those that passed and those that failed."""
    if proposal.level is None:
        return []
    heads = {
        "verified": "Verified by the agent in the CRM",
        "uncertain": "Uncertain match; what was compared",
        "new": "Not in the CRM; what the agent searched",
    }
    lines = [f"{heads[proposal.level]}: {proposal.justification}"] if proposal.justification else []
    record = "no existing record of that name" if proposal.level == "new" else "the record exists"
    checks = f"Checks: {record}; quote found in the source; unique key"
    if proposal.failed_checks:
        checks += f". Not verified: {', '.join(proposal.failed_checks)}"
    return [*lines, checks]


def _write_proposal(crm: Crm, source: Source, proposal: Proposal, written: Written) -> None:
    if proposal.kind in ("create_contact", "create_account"):
        # Read again just before writing: two colleagues may have forwarded the same mail.
        twin = pending_twin(crm, proposal, source.identity)
        if twin:
            written.proposed_elsewhere[proposal.key] = twin
            return
    link = source_link(source, proposal.quote)
    try:
        record = proposal_record(proposal, source, written.note_id, link)
        written.proposals[proposal.key] = crm.create("proposal", record)
    except DuplicateError:
        written.already_proposed.append(proposal.key)


def pending_twin(crm: Crm, proposal: Proposal, source_key: str) -> str | None:
    """The name of a pending creation, from another source, that would create the same person or company.

    The values are compared, not the keys: a person proposed once with an address and once without has two keys.
    """
    pending = [
        p for kind in ("create_contact", "create_account") for p in crm.find("proposal", kind=kind, status="pending")
    ]
    for other in pending:
        if other["source_key"] == source_key:
            continue
        values = json.loads(other["plan"])["values"]
        both_accounts = proposal.kind == other["kind"] == "create_account"
        if both_accounts and _same_company(proposal.values, values):
            return other["name"]
        mine, theirs = _people(proposal.kind, proposal.values), _people(other["kind"], values)
        if any(_same_person(a, b) for a in mine for b in theirs):
            return other["name"]
    return None


def _same_company(a: dict, b: dict) -> bool:
    number = (a.get("registry") or {}).get("number")
    host = a.get("mail_host")
    return bool(
        (number and number == (b.get("registry") or {}).get("number"))
        or (host and host == b.get("mail_host"))
        or account_key(a["name"]) == account_key(b["name"])
    )


def _people(kind: str, values: dict) -> list[dict]:
    return [values] if kind == "create_contact" else values.get("contacts") or []


def _same_person(a: dict, b: dict) -> bool:
    if a.get("email") and b.get("email"):
        return a["email"].lower() == b["email"].lower()
    names = [plain(f"{p.get('first_name') or ''} {p.get('last_name') or ''}") for p in (a, b)]
    companies = [plain(p.get("account")) for p in (a, b)]
    return names[0] == names[1] and (not all(companies) or companies[0] == companies[1])


def _retire_vanished(crm: Crm, source: Source, plan: Plan, written: Written) -> None:
    """A pending proposal whose element is gone from the new version of its source is obsolete."""
    keys = {p.key for p in plan.proposals}
    for pending in crm.find("proposal", source_key=source.identity, status="pending"):
        if pending["key"] not in keys:
            result = "The new version of the source no longer contains this element."
            crm.update("proposal", pending["id"], {"status": "obsolete", "result": result})
            written.obsolete.append(pending["name"])


# --- The note's title ------------------------------------------------------------------------------------


def note_title(source: Source, plan: Plan, snapshot: Snapshot) -> str:
    """ "2026-11-18 Call: Sandriac (Maëlle Darvigeon)"."""
    company, contact = _note_subject(source, plan, snapshot)
    title = f"{source.anchor.isoformat()} {_note_kind(source)}"
    if company and contact:
        return f"{title}: {company} ({contact})"
    return f"{title}: {company or contact}" if company or contact else title


def _note_kind(source: Source) -> str:
    if source.origin != "note":
        return source.origin.capitalize()
    first = (source.title.split() or [""])[0]
    return first.capitalize() if plain(first) in MEETING_WORDS else "Note"


def _note_subject(source: Source, plan: Plan, snapshot: Snapshot) -> tuple[str | None, str | None]:
    """(company, person): the person met if linked, else the first one linked, else the first one proposed."""
    met = {plain(p["name"]) for p in source.met if p.get("name")}
    if source.sender:
        met.add(plain(source.sender["name"]))
    if plan.link_contacts:
        name = next((n for n in plan.link_contacts if plain(n) in met), next(iter(plan.link_contacts)))
        contact = next(c for c in snapshot.contacts if c["id"] == plan.link_contacts[name])
        account = snapshot.account_of(contact)
        return (_short_name(account) if account else None), name
    created = next((p for p in plan.proposals if p.kind == "create_contact"), None)
    if created:
        return _short_name(snapshot.accounts_by_id[created.account_id]), created.target
    account_id = next(iter(plan.link_accounts.values()), None)
    return (_short_name(snapshot.accounts_by_id[account_id]) if account_id else None), None


def _short_name(account: dict) -> str:
    return next(iter(account.get("aliases") or ()), account["name"])


def cite_note(proposal: Proposal, source: Source, title: str) -> None:
    """A task names its source by the title of the note, which is what the CRM shows."""
    if proposal.kind == "create_task":
        description = proposal.values["description"]
        proposal.values["description"] = description.replace(f"Source: {source.label},", f"Source: {title},")
