"""The answer was yes: replay what waited on the question "is this the same company?".

The same `plan()` runs again on the held statements, with the confirmed name taken as an alias of the record. Facts
follow the usual rules (a known one is confirmed). A stage, a task or a new figure becomes a proposal of its own:
confirming a name never commits a deal.
"""

from __future__ import annotations

import re
from datetime import date

from .crm import Crm, DuplicateError
from .execute import cite_note, proposal_record, write_facts
from .planning import Snapshot, plan
from .sources import Source, SourceLink
from .text import plural

# What an approval still leaves to a person; the question itself is answered.
SEPARATE = {"change_stage": "stage change", "create_task": "task", "update_field": "field update"}
HELD_ONLY = ("linked_record", "linked_to_confirm", "subject_record", "link")


def replay_waiting(crm: Crm, values: dict, stored_plan: dict) -> list[str]:
    """What was done, in readable steps."""
    waiting = values.get("waiting")
    if not waiting:
        return []
    snapshot = Snapshot.load(crm)
    account = snapshot.accounts_by_id.get(values["account_id"])
    if account is None:
        return ["what waited was not replayed: the account no longer exists"]
    account["aliases"] = [*(account.get("aliases") or ()), waiting["mention"]]

    extraction, spoken_names = _held_extraction(waiting, account["name"])
    source = _confirmed_source(waiting, extraction, spoken_names, stored_plan["source"])
    decided = plan(source, extraction, snapshot)

    record = next(iter(crm.find("source", key=source.identity)), {})
    note_id = record.get("note_id")
    write_facts(crm, decided, source.anchor.isoformat(), note_id)
    known, confirmed, created = (len(x) for x in (decided.facts_known, decided.facts_confirm, decided.facts_create))
    done = [f"{plural(confirmed, 'fact')} confirmed, {created} created, {known} already on the account"]
    links = {e["quote"]: e["link"] for kind in ("facts", "stages", "commitments") for e in waiting[kind]}
    title = crm.get("note", note_id)["title"] if note_id else source.label
    for proposal in decided.proposals:
        what = SEPARATE.get(proposal.kind)
        if what:
            cite_note(proposal, source, title)
            link = SourceLink(**links.get(proposal.quote, {}))
            try:
                new_id = crm.create("proposal", proposal_record(proposal, source, note_id, link))
                done.append(f"{what} proposed separately ({crm.get('proposal', new_id)['name']})")
            except DuplicateError:
                done.append(f"{what} already proposed")
    return done + [f"left out: {ignored}" for ignored in decided.ignored if ignored.kind == "stage"]


def _held_extraction(waiting: dict, account: str) -> tuple[dict, list[str]]:
    """The held statements as an extraction, and the record names the question showed to the person."""
    spoken = re.compile(rf"(?<!\w){re.escape(waiting['mention'])}(?!\w)")
    facts, confirmed = [], []
    for held in waiting["facts"]:
        fact = {k: v for k, v in held.items() if k not in HELD_ONLY}
        fact["text"] = spoken.sub(lambda _: account, fact["text"])  # the quote stays word for word
        for source_field, field in (("linked_record", "linked_entity"), ("subject_record", "entity")):
            if held.get(source_field):
                fact[field] = held[source_field]
                confirmed.append(held[source_field])
        facts.append(fact)
    extraction = {
        "entities": [waiting["entity"]],
        "facts": facts,
        "stage_suggestions": [_without_link(s) for s in waiting["stages"]],
        "commitments": [_without_link(c) for c in waiting["commitments"]],
    }
    return extraction, confirmed


def _without_link(element: dict) -> dict:
    return {k: v for k, v in element.items() if k != "link"}


def _confirmed_source(waiting: dict, extraction: dict, confirmed: list[str], identity: str) -> Source:
    """The source reduced to what is replayed. The approval is the proof that the confirmed names were meant."""
    quotes = [e["quote"] for elements in extraction.values() for e in elements]
    return Source(
        identity=identity,
        origin=waiting["origin"],
        title=waiting["title"],
        anchor=date.fromisoformat(waiting["anchor"]),
        author="",
        text="\n".join([waiting["mention"], *confirmed, *quotes]),
        content_hash="",
        from_staff=True,  # a stage is only ever held when its source was allowed to suggest it
    )
