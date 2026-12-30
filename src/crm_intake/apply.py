"""Apply one approved proposal. The CRM may have changed since it was written, so it is read again.

Idempotent: an applied proposal is not applied twice, and a change someone already made by hand is reported, not
repeated. A stage or a field that has moved since the proposal is left alone. The outcome goes back to the proposal:
"applied" with what was done, or "error" with the reason.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass

from .activity import log_mail
from .crm import Crm, CrmError
from .crm.base import STAGE_DATES
from .execute import link_note
from .planning.wording import stage_label
from .replay import replay_waiting
from .resolution import CANDIDATE, CERTAIN, Known, account_key, contact_key, match
from .text import plain, plural


@dataclass(frozen=True)
class Outcome:
    outcome: str  # applied | already_applied | ignored | error
    message: str


def apply(crm: Crm, proposal_id: str) -> Outcome:
    proposal = crm.get("proposal", proposal_id)
    name, status = proposal["name"], proposal["status"]
    if status == "applied":
        return Outcome("already_applied", f"{name}: already applied, nothing to do")
    if status != "approved":
        return Outcome("ignored", f'{name}: status "{status}", not "approved"; nothing is applied')
    try:
        stored = json.loads(proposal["plan"])
        done = "; ".join(WRITERS[proposal["kind"]](crm, stored["values"], proposal))
        crm.update("proposal", proposal_id, {"status": "applied", "result": done})
    except (CrmError, KeyError, ValueError) as error:
        message = f"not applied: {error}"
        crm.update("proposal", proposal_id, {"status": "error", "result": message})
        return Outcome("error", f"{name}: {message}")
    return Outcome("applied", f"{name}: {done}")


def approved(crm: Crm) -> list[str]:
    """Ids of the proposals approved and not applied yet."""
    return [p["id"] for p in crm.find("proposal", status="approved")]


# --- Changes to an existing record -------------------------------------------------------------------------


def _change_stage(crm: Crm, values: dict, proposal: dict) -> list[str]:
    account = crm.get("account", values["account_id"])
    if account["stage"] == values["to"]:
        return [f"{account['name']} is already {stage_label(values['to'])}"]
    if account["stage"] != values["from"]:
        now, then = stage_label(account["stage"]), stage_label(values["from"])
        raise CrmError(f"{account['name']} is now {now}, not {then} as when this was proposed: decide by hand")
    fields = {"stage": values["to"]}
    date_field = STAGE_DATES.get(values["to"])
    if date_field and not account[date_field]:
        fields[date_field] = values["date"]
    crm.update("account", account["id"], fields)
    return [f"{account['name']}: stage {stage_label(account['stage'])} to {stage_label(values['to'])}"]


def _update_field(crm: Crm, values: dict, proposal: dict) -> list[str]:
    account, field = crm.get("account", values["account_id"]), values["field"]
    if account[field] == values["new"]:
        return [f"{account['name']}: {field} is already {values['new']}"]
    if account[field] != values["old"]:
        raise CrmError(
            f"{account['name']}: {field} is now {account[field]}, not {values['old']} as when this was proposed: "
            "decide by hand"
        )
    crm.update("account", account["id"], {field: values["new"]})
    return [f"{account['name']}: {field} {account[field]} to {values['new']}"]


def _create_task(crm: Crm, values: dict, proposal: dict) -> list[str]:
    who = {k: values[k] for k in ("contact_id", "account_id") if values[k]}
    who = {"contact_id": who["contact_id"]} if "contact_id" in who else who
    if crm.find("task", subject=values["subject"], closed=False, **who):
        return [f'task "{values["subject"]}" already open']
    origin = {k: proposal[k] for k in ("source_url", "spoken_at", "note_id")}
    crm.create("task", {**values, **origin, "closed": False})
    return [f'task created: "{values["subject"]}", {values["due_date"] or "no date"}']


def _link_note(crm: Crm, values: dict, proposal: dict) -> list[str]:
    done = [_link(crm, proposal, values.get("account_id") or values["contact_id"])]
    return done + replay_waiting(crm, values, json.loads(proposal["plan"]))


def _link(crm: Crm, proposal: dict, record_id: str) -> str:
    note_id = _note_of(crm, proposal)
    if not note_id:
        return "the note of the source no longer exists: nothing linked"
    return "note linked" if link_note(crm, note_id, record_id) else "note already linked"


def _note_of(crm: Crm, proposal: dict) -> str | None:
    """The source's note: read from the source, since a proposal may be older than it."""
    return next((s["note_id"] for s in crm.find("source", key=proposal["source_key"])), None)


# --- Creations -------------------------------------------------------------------------------------------


def _create_contact(crm: Crm, values: dict, proposal: dict) -> list[str]:
    return _write_contact(crm, values, values["account_id"], values["account"], proposal)


def _create_account(crm: Crm, values: dict, proposal: dict) -> list[str]:
    """The company, then its note, facts and people, in this order. A failure keeps the steps already written."""
    done: list[str] = []
    try:
        account_id = _account(crm, values, done)
        done.append(_link(crm, proposal, account_id))
        if values["facts"]:
            _write_facts(crm, values["facts"], account_id, _note_of(crm, proposal))
            done.append(plural(len(values["facts"]), "fact") + " written")
        for contact in values["contacts"]:
            done += _write_contact(crm, contact, account_id, values["name"], proposal)
    except CrmError as error:
        raise CrmError(f"{error}; steps already written: {'; '.join(done) or 'none'}") from error
    return done


def _account(crm: Crm, values: dict, done: list[str]) -> str:
    registry = values["registry"] or {}
    existing, why = _existing_account(crm, values, registry.get("number"))
    if existing:
        done.append(f"the account {existing['name']} already exists ({why}): none created")
        return existing["id"]
    if registry:
        origin = f"Company registry: {registry['name']}, {registry['number']} ({registry['url']})"
    else:
        origin = "Created from a mail; absent from the company registry at that time."
    fields = {
        "name": values["name"],
        "kind": values["kind"],
        "subtype": values["subtype"],
        "registry_number": registry.get("number"),
        "city": registry.get("city"),
        "postal_code": registry.get("postal_code"),
        "mail_host": values["mail_host"],
        "description": origin,
    }
    account_id, created = crm.upsert("account", "key", account_key(values["name"]), fields)
    done.append(f"account {values['name']} {'created' if created else 'already there (same key)'}")
    return account_id


def _existing_account(crm: Crm, values: dict, number: str | None) -> tuple[dict | None, str]:
    accounts = crm.find("account")
    for field, value, why in (
        ("registry_number", number, "same registry number"),
        ("mail_host", values["mail_host"], "same mail domain"),
    ):
        same = next((a for a in accounts if value and a[field] == value), None)
        if same:
            return same, why
    found = match(values["name"], [Known(a["name"], tuple(a["aliases"] or ()), a) for a in accounts])
    if found.status == CERTAIN:
        return found.records[0], found.reason
    if found.status == CANDIDATE:  # unknown when it was proposed, so this look-alike is recent
        raise CrmError(f'"{values["name"]}" looks like {" or ".join(found.names)}, added since: decide by hand')
    return None, ""


def _write_facts(crm: Crm, facts: list[dict], account_id: str, note_id: str | None) -> None:
    existing = {(f["type"], f["text"]) for f in crm.find("fact", account_id=account_id)}
    for fact in facts:
        fields = {k: v for k, v in fact.items() if k != "key"} | {
            "account_id": account_id,
            "note_id": note_id,
        }
        if fact.get("key"):
            crm.upsert("fact", "key", fact["key"], fields)
        elif (fact["type"], fact["text"]) not in existing:
            crm.create("fact", fields)


def _write_contact(crm: Crm, values: dict, account_id: str, account: str, proposal: dict) -> list[str]:
    found = existing_contact(crm, values, account_id)
    if found:
        contact_id, last = found["id"], found["last_contact"]
        done = [f"the contact {found['name']} already exists: none created"]
    else:
        key = contact_key(values["first_name"], values["last_name"], values["email"], account)
        fields = {k: values[k] for k in ("first_name", "last_name", "email", "phone")}
        fields |= {
            "title": values["role"],
            "account_id": account_id,
            "owner_id": crm.get("account", account_id)["owner_id"],
        }
        contact_id, created = crm.upsert("contact", "key", key, fields)
        last = None
        name = f"{values['first_name']} {values['last_name']}".strip()
        done = [f"contact {name} {'created' if created else 'already there (same key)'}"]
    done.append(_link(crm, proposal, contact_id))
    met = values.get("last_contact")  # only the sender of a mail was met
    if met and (last is None or last < met):
        crm.update("contact", contact_id, {"last_contact": met})
        done.append(f"last contact {met}")
    if values.get("mail") and log_mail(crm, contact_id, account_id, values["mail"], _note_of(crm, proposal)):
        done.append("mail logged")
    return done


def existing_contact(crm: Crm, values: dict, account_id: str | None) -> dict | None:
    """Same address, else same name in the same company: created by hand, or by another proposal, meanwhile."""
    if values.get("email"):
        same = [c for c in crm.find("contact") if (c["email"] or "").lower() == values["email"].lower()]
        if same:
            return same[0]
    name = plain(f"{values['first_name']} {values['last_name']}")
    return next((c for c in crm.find("contact", account_id=account_id) if plain(c["name"]) == name), None)


WRITERS: dict[str, Callable[[Crm, dict, dict], list[str]]] = {
    "change_stage": _change_stage,
    "create_account": _create_account,
    "create_contact": _create_contact,
    "create_task": _create_task,
    "link_note": _link_note,
    "update_field": _update_field,
}
