"""One interface, two implementations: the same tests on both. Salesforce answers from a fake org."""

import json
import re
import threading

import pytest

import dataset
from crm_intake.apply import apply
from crm_intake.crm import CrmError, DuplicateError, MemoryCrm
from crm_intake.crm.base import TABLES
from crm_intake.crm.salesforce import SalesforceCrm
from crm_intake.intake import process_source

from .fake_salesforce import salesforce


@pytest.fixture(params=["memory", "salesforce"])
def crm(request):
    return MemoryCrm() if request.param == "memory" else salesforce()[0]


def test_a_record_comes_back_as_written(crm):
    fields = {"name": "Groupe Talmeric", "key": "talmeric", "aliases": ["Talmeric", "GT"], "ebitda": 4_000_000}
    account = crm.get("account", crm.create("account", fields))
    assert {k: account[k] for k in fields} == fields
    assert account["stage"] is None and "registry_number" in account


def test_find_combines_equalities(crm):
    for name, closed in (("one", True), ("two", False), ("it's \\ three", False)):
        crm.create("task", {"subject": name, "closed": closed, "due_date": "2026-11-18"})
    assert [t["subject"] for t in crm.find("task", closed=False, due_date="2026-11-18")] == ["two", "it's \\ three"]
    assert len(crm.find("task", subject="it's \\ three", contact_id=None)) == 1
    assert crm.find("task", subject="four") == []


def test_every_page_is_read(crm):
    for number in range(12):
        crm.create("member", {"name": f"M{number}"})
    assert len(crm.find("member")) == 12


@pytest.mark.parametrize(
    "table, field", [("source", "key"), ("proposal", "key"), ("fact", "key"), ("contact", "key"), ("account", "key")]
)
def test_a_unique_field_refuses_a_duplicate(crm, table, field):
    crm.create(table, {field: "same"})
    other = crm.create(table, {field: "other"})
    crm.create(table, {})  # an empty key is not a duplicate
    crm.create(table, {})
    with pytest.raises(DuplicateError):
        crm.create(table, {field: "same"})
    with pytest.raises(DuplicateError):
        crm.update(table, other, {field: "same"})
    assert len(crm.find(table)) == 4


def test_upsert_creates_then_updates(crm):
    first, created = crm.upsert("fact", "key", "mandate|a & b|c/d", {"text": "One."})
    again, created_again = crm.upsert("fact", "key", "mandate|a & b|c/d", {"text": "Two."})
    assert (created, created_again, first) == (True, False, again)
    assert [f["text"] for f in crm.find("fact")] == ["Two."]
    with pytest.raises(CrmError):
        crm.upsert("fact", "text", "Two.", {})


def test_an_update_can_empty_a_field(crm):
    contact = crm.create("contact", {"last_name": "Trégarvan", "coverage": "reminder_due"})
    crm.update("contact", contact, {"coverage": None})
    assert crm.get("contact", contact)["coverage"] is None and crm.get("contact", contact)["name"] == "Trégarvan"


def test_mistakes_are_errors(crm):
    account = crm.create("account", {"name": "Tirovane"})
    for call in (
        lambda: crm.get("account", "nowhere"),
        lambda: crm.update("account", "nowhere", {"name": "x"}),
        lambda: crm.create("account", {"nmae": "x"}),
        lambda: crm.find("account", nmae="x"),
        lambda: crm.update("source", crm.create("source", {}), {"modified_at": "2026-01-01"}),
    ):
        with pytest.raises(CrmError):
            call()
    assert crm.get("account", account)["name"] == "Tirovane"


def test_the_engine_gives_the_same_crm_through_both():
    """The three sources, then every proposal approved: record for record, the two CRMs hold the same thing."""
    memory, through_api = MemoryCrm(), salesforce()[0]
    states = []
    for crm in (memory, through_api):
        dataset.load(crm)
        for name in ("call", "note", "mail"):
            answer = dataset.extraction(name)
            process_source(crm, dataset.source(name), lambda *_, a=answer: a, dataset.look_up)
        for _ in range(2):  # an approved question proposes more
            for proposal in crm.find("proposal", status="pending"):
                crm.update("proposal", proposal["id"], {"status": "approved"})
                assert apply(crm, proposal["id"]).outcome == "applied"
        states.append(contents(crm))
    assert states[0] == states[1]
    assert len(states[0]["note_link"]) > 10 and all("note#" in link["note_id"] for link in states[0]["note_link"])


def contents(crm) -> dict[str, list[dict]]:
    """Every record of every table, each id replaced by its table and rank, wherever it appears."""
    tables = {table: crm.find(table) for table in TABLES}
    ranks = {row["id"]: f"{table}#{n}" for table, rows in tables.items() for n, row in enumerate(rows, start=1)}
    any_id = re.compile("|".join(rf"{re.escape(i)}(?!\d)" for i in sorted(ranks, key=len, reverse=True)))

    def comparable(row):
        row = {k: v for k, v in row.items() if k != "modified_at" and v not in (None, [], "")}
        if row.get("plan"):
            row["plan"] = json.dumps(json.loads(row["plan"]), sort_keys=True)
        return json.loads(any_id.sub(lambda found: ranks[found[0]], json.dumps(row)))

    for note in tables["note"]:
        note.pop("body")  # written, never read back
    return {table: [comparable(row) for row in rows] for table, rows in tables.items()}


# --- Memory only ------------------------------------------------------------------------------------------


def test_simultaneous_creations_of_one_key_leave_one_record():
    crm, refused = MemoryCrm(), []
    start = threading.Barrier(16)

    def create():
        start.wait()
        try:
            crm.create("source", {"key": "call:1"})
        except DuplicateError:
            refused.append(1)

    threads = [threading.Thread(target=create) for _ in range(16)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(refused) == 15 and len(crm.find("source")) == 1


def test_what_is_read_cannot_change_the_crm():
    crm = MemoryCrm()
    account = crm.create("account", {"name": "Tirovane", "aliases": ["T"]})
    crm.get("account", account)["aliases"].append("X")
    assert crm.get("account", account)["aliases"] == ["T"]


# --- Salesforce only --------------------------------------------------------------------------------------


def test_a_hostile_quote_is_escaped_in_rich_text():
    crm, org = salesforce()
    proposal = crm.create("proposal", {"quote": '<img src=x onerror="steal()">'})
    assert org.rows["Proposal__c"][proposal]["Quote__c"].startswith("&lt;img")
    assert crm.get("proposal", proposal)["quote"].startswith("<img")


def test_a_note_is_encoded_and_linked_for_everyone():
    crm, org = salesforce()
    note = crm.create("note", {"title": "T", "body": "é"})
    crm.create("note_link", {"note_id": note, "record_id": "r"})
    assert org.rows["ContentNote"][note]["Content"] == "w6k="
    assert org.rows["ContentDocumentLink"][next(iter(org.rows["ContentDocumentLink"]))]["ShareType"] == "V"


def test_the_environment_must_be_complete(monkeypatch):
    for name in ("SF_DOMAIN", "SF_CLIENT_ID", "SF_CLIENT_SECRET"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(CrmError, match="SF_DOMAIN, SF_CLIENT_ID, SF_CLIENT_SECRET"):
        SalesforceCrm.from_env()
