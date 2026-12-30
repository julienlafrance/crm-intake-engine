"""The invented fund: loads the records into any CRM, with the engine's own keys."""

from __future__ import annotations

import json
from pathlib import Path

from crm_intake.crm import Crm
from crm_intake.intake import Extraction
from crm_intake.keys import fact_key
from crm_intake.registry import Lookup, select
from crm_intake.resolution import account_key, contact_key
from crm_intake.sources import Source, from_call, from_mail, from_note_file

HERE = Path(__file__).resolve().parent


def read(name: str):
    return json.loads((HERE / f"{name}.json").read_text(encoding="utf-8"))


def load(crm: Crm) -> None:
    """Members, accounts, contacts, facts, tasks and events."""
    members = {m["name"]: crm.create("member", m) for m in read("members")}
    accounts = {}
    for row in read("accounts"):
        fields = {k: v for k, v in row.items() if k != "owner"}
        fields |= {"key": account_key(row["name"]), "owner_id": members.get(row.get("owner"))}
        accounts[row["name"]] = crm.create("account", fields)
    contacts = {}
    for row in read("contacts"):
        fields = {k: v for k, v in row.items() if k not in ("company", "owner")}
        fields["key"] = contact_key(row["first_name"], row["last_name"], row["email"], row["company"])
        fields |= {"account_id": accounts[row["company"]], "owner_id": members[row["owner"]]}
        contacts[f"{row['first_name']} {row['last_name']}"] = crm.create("contact", fields)
    for row in read("facts"):
        fields = {k: v for k, v in row.items() if k not in ("account", "linked")}
        fields |= {"account_id": accounts[row["account"]], "last_confirmed": row["date"], "classification": "internal"}
        fields["key"] = fact_key(row["type"], row["account"], row.get("linked"))
        crm.create("fact", fields)
    for row in read("tasks"):
        links = {"contact_id": contacts.get(row.get("contact")), "account_id": accounts.get(row.get("account"))}
        crm.create(
            "task", {k: row[k] for k in ("subject", "kind", "due_date", "responsible")} | links | {"closed": False}
        )
    for row in read("events"):
        crm.create("event", {"subject": row["subject"], "date": row["date"], "contact_id": contacts[row["contact"]]})


def source(name: str) -> Source:
    """call, note or mail."""
    if name == "note":
        return from_note_file((HERE / "sources" / "note.md").read_text(encoding="utf-8"))
    payload = read(f"sources/{name}")
    return from_call(payload) if name == "call" else from_mail(payload)


def extraction(name: str) -> Extraction:
    """The hand-written extraction of a source. No model produced it."""
    saved = read(f"extractions/{name}")
    return Extraction(saved["content"], {k: (level, failed) for k, (level, failed) in saved["levels"].items()})


def look_up(name: str) -> Lookup:
    """The company registry, answered from the invented entries of `registry.json`."""
    return select(name, read("registry"))
