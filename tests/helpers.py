"""Builders shared by the tests: the invented CRM, and the elements of an extraction."""

from __future__ import annotations

from datetime import date

import dataset
from crm_intake.crm import MemoryCrm
from crm_intake.planning import Plan, Proposal, Snapshot, plan
from crm_intake.sources import Source, from_note

DAY = date(2026, 11, 18)


def loaded_crm() -> MemoryCrm:
    crm = MemoryCrm()
    dataset.load(crm)
    return crm


def snapshot() -> Snapshot:
    return Snapshot.load(loaded_crm())


def account(crm: MemoryCrm, name: str) -> dict:
    return crm.find("account", name=name)[0]


def contact(crm: MemoryCrm, name: str) -> dict:
    return next(c for c in crm.find("contact") if c["name"] == name)


def entity(name: str, quote: str | None = None, **fields) -> dict:
    defaults = {"type": "prospect", "company": None, "role": None, "email": None, "phone": None}
    defaults |= {"crm_record": None, "justification": "", "level": "new"}
    return {"name": name, "quote": quote or name} | defaults | fields


def person(name: str, quote: str | None = None, **fields) -> dict:
    return entity(name, quote, type="person", **fields)


def fact(about: str, text: str, quote: str, type: str = "other", **fields) -> dict:
    defaults = {"indicator": None, "linked_entity": None, "period": None, "value": None, "unit": None}
    return (
        {"entity": about, "type": type, "text": text, "quote": quote, "classification": "internal"} | defaults | fields
    )


def stage(about: str, to: str, quote: str) -> dict:
    return {"entity": about, "stage": to, "justification": "said", "quote": quote}


def commitment(about: str, expression: str, quote: str, action: str = "follow_up", topic: str = "The file.") -> dict:
    return {"entity": about, "expression": expression, "action": action, "topic": topic, "quote": quote}


def extraction(entities=(), facts=(), stages=(), commitments=(), instructions=()) -> dict:
    return {
        "entities": list(entities),
        "facts": list(facts),
        "stage_suggestions": list(stages),
        "commitments": list(commitments),
        "detected_instructions": list(instructions),
    }


def note(text: str, day: date = DAY, title: str = "Point dossiers") -> Source:
    return from_note(text, day, "Basile Hautrivel", title)


def decide(text: str, content: dict, suggestions: dict | None = None, day: date = DAY) -> Plan:
    return plan(note(text, day), content, snapshot(), suggestions=suggestions)


def suggestion(record: str, kind: str = "company", level: str = "uncertain") -> dict:
    return {"kind": kind, "record": record, "level": level, "failed_checks": [], "justification": "looked alike"}


def kinds(decided: Plan) -> list[tuple[str, str]]:
    return [(p.kind, p.target) for p in decided.proposals]


def proposal(decided: Plan, kind: str, target: str) -> Proposal:
    return next(p for p in decided.proposals if (p.kind, p.target) == (kind, target))


def mail(name: str, address: str, subject: str, body: str, headers: dict | None = None, **fields) -> dict:
    return {
        "id": "message-1",
        "internetMessageId": f"<{subject}@test.example>",
        "subject": subject,
        "from": {"emailAddress": {"name": name, "address": address}},
        "receivedDateTime": "2026-11-18T08:30:00Z",
        "uniqueBody": {"contentType": "text", "content": body},
        "internetMessageHeaders": [{"name": k, "value": v} for k, v in (headers or {}).items()],
        "isDraft": False,
    } | fields
