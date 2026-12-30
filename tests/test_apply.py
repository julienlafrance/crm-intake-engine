"""Applying a proposal: only if approved, only once, and never against what the CRM says now."""

import pytest

import dataset
from crm_intake.apply import apply, approved
from crm_intake.crm import CrmError
from crm_intake.intake import Extraction, process_source

from .helpers import account, commitment, contact, entity, extraction, fact, loaded_crm, note, person, stage

NOTE = "Tirovane avance, Ilan Verdorgne, Rivandel Voiles"


def proposed(kind, *entities, crm=None, **parts):
    """(crm, id) of the approved proposal of that kind."""
    crm = crm or loaded_crm()
    answer = Extraction(extraction(entities, **parts))
    process_source(crm, note(NOTE), lambda *_: answer, dataset.look_up)
    (found,) = crm.find("proposal", kind=kind)
    crm.update("proposal", found["id"], {"status": "approved"})
    return crm, found["id"]


TIROVANE = entity("Tirovane")
NEWCOMER = person("Ilan Verdorgne", company="Tirovane", role="Director", phone="06 39 98 00 01")


@pytest.mark.parametrize(
    "status, outcome", [("pending", "ignored"), ("rejected", "ignored"), ("applied", "already_applied")]
)
def test_only_an_approved_proposal_is_applied(status, outcome):
    crm, proposal = proposed("change_stage", TIROVANE, stages=[stage("Tirovane", "qualified", "Tirovane avance")])
    crm.update("proposal", proposal, {"status": status})
    assert apply(crm, proposal).outcome == outcome and account(crm, "Tirovane")["stage"] == "lead"


def test_a_stage_change_sets_the_stage_and_its_date_once():
    crm, proposal = proposed("change_stage", TIROVANE, stages=[stage("Tirovane", "qualified", "Tirovane avance")])
    assert approved(crm) == [proposal]
    assert apply(crm, proposal).outcome == "applied" and approved(crm) == []
    changed = account(crm, "Tirovane")
    assert (changed["stage"], changed["qualified_date"]) == ("qualified", "2026-11-18")
    crm.update("account", changed["id"], {"stage": "review"})
    assert apply(crm, proposal).outcome == "already_applied" and account(crm, "Tirovane")["stage"] == "review"


def test_a_lost_deal_keeps_the_day_it_was_lost():
    crm, proposal = proposed("change_stage", TIROVANE, stages=[stage("Tirovane", "lost", "Tirovane avance")])
    apply(crm, proposal)
    assert account(crm, "Tirovane")["lost_date"] == "2026-11-18"


def test_a_stage_changed_meanwhile_is_not_overwritten():
    crm, proposal = proposed("change_stage", TIROVANE, stages=[stage("Tirovane", "qualified", "Tirovane avance")])
    crm.update("account", account(crm, "Tirovane")["id"], {"stage": "lost"})
    outcome = apply(crm, proposal)
    assert outcome.outcome == "error" and "is now lost, not lead" in outcome.message
    assert account(crm, "Tirovane")["stage"] == "lost"


def test_a_field_corrected_meanwhile_is_not_overwritten():
    said = fact("Tirovane", "EBITDA.", "Tirovane avance", type="figure", indicator="ebitda", value=15e6)
    crm, proposal = proposed("update_field", TIROVANE, facts=[said])
    crm.update("account", account(crm, "Tirovane")["id"], {"ebitda": 13e6})
    outcome = apply(crm, proposal)
    assert outcome.outcome == "error" and "ebitda is now 13000000" in outcome.message
    assert account(crm, "Tirovane")["ebitda"] == 13e6


def test_a_change_already_made_by_hand_is_reported_not_repeated():
    crm, proposal = proposed("change_stage", TIROVANE, stages=[stage("Tirovane", "qualified", "Tirovane avance")])
    crm.update("account", account(crm, "Tirovane")["id"], {"stage": "qualified"})
    assert "already qualified" in apply(crm, proposal).message


def test_a_field_is_updated():
    said = fact("Tirovane", "EBITDA.", "Tirovane avance", type="figure", indicator="ebitda", value=15e6)
    crm, proposal = proposed("update_field", TIROVANE, facts=[said])
    apply(crm, proposal)
    assert account(crm, "Tirovane")["ebitda"] == 15e6


def test_a_task_is_created_once_with_its_source():
    said = commitment("Tirovane", "dans trois mois", "Tirovane avance")
    crm, proposal = proposed("create_task", TIROVANE, commitments=[said])
    before = len(crm.find("task"))
    apply(crm, proposal)
    crm.update("proposal", proposal, {"status": "approved"})  # approved again by mistake
    assert "already open" in apply(crm, proposal).message and len(crm.find("task")) == before + 1
    (task,) = crm.find("task", due_date="2027-02-18")
    assert '2026-11-18 Note: Tirovane, "Tirovane avance"' in task["description"] and task["note_id"]


def test_a_contact_is_created_with_the_owner_of_the_account():
    crm, proposal = proposed("create_contact", NEWCOMER)
    apply(crm, proposal)
    created = contact(crm, "Ilan Verdorgne")
    assert created["title"] == "Director" and created["phone"] == "06 39 98 00 01"
    assert created["owner_id"] == account(crm, "Tirovane")["owner_id"]
    assert crm.find("note_link", record_id=created["id"])


def test_a_contact_created_by_hand_meanwhile_is_not_duplicated():
    crm, proposal = proposed("create_contact", NEWCOMER)
    by_hand = {"first_name": "ILAN", "last_name": "Verdorgne", "account_id": account(crm, "Tirovane")["id"]}
    crm.create("contact", by_hand)
    assert "already exists" in apply(crm, proposal).message
    assert sum(c["last_name"] == "Verdorgne" for c in crm.find("contact")) == 1


RIVANDEL = (entity("Rivandel Voiles"), person("Ilan Verdorgne", company="Rivandel Voiles"))
RETIRES = fact("Rivandel Voiles", "The founder retires.", "Rivandel Voiles")


def test_an_account_is_created_with_its_people_facts_and_note():
    crm, proposal = proposed("create_account", *RIVANDEL, facts=[RETIRES])
    apply(crm, proposal)
    created = account(crm, "Rivandel Voiles")
    assert (created["key"], created["registry_number"], created["kind"]) == ("rivandel voiles", "000417293", "prospect")
    assert contact(crm, "Ilan Verdorgne")["account_id"] == created["id"]
    assert [f["text"] for f in crm.find("fact", account_id=created["id"])] == ["The founder retires."]
    assert crm.find("note_link", record_id=created["id"])


@pytest.mark.parametrize(
    "by_hand", [{"name": "RIVANDEL VOILES SAS"}, {"name": "Autre nom", "registry_number": "000417293"}]
)
def test_an_account_created_by_hand_meanwhile_is_completed_not_duplicated(by_hand):
    crm, proposal = proposed("create_account", *RIVANDEL)
    existing = crm.create("account", by_hand)
    number = len(crm.find("account"))
    assert "none created" in apply(crm, proposal).message
    assert len(crm.find("account")) == number and contact(crm, "Ilan Verdorgne")["account_id"] == existing


def test_a_failure_keeps_the_proposal_and_says_what_was_done():
    crm, proposal = proposed("create_account", *RIVANDEL)
    create = crm.create

    def refuse_contacts(table, fields):
        if table == "contact":
            raise CrmError("contacts are read-only today")
        return create(table, fields)

    crm.create = refuse_contacts
    outcome = apply(crm, proposal)
    assert outcome.outcome == "error" and "steps already written: account Rivandel Voiles created" in outcome.message
    assert crm.get("proposal", proposal)["status"] == "error"
    crm.create = create
    crm.update("proposal", proposal, {"status": "approved"})
    assert apply(crm, proposal).outcome == "applied"
    assert len(crm.find("account", name="Rivandel Voiles")) == 1 and contact(crm, "Ilan Verdorgne")


def test_a_look_alike_added_meanwhile_stops_the_creation():
    crm, proposal = proposed("create_account", *RIVANDEL)
    crm.create("account", {"name": "Rivandele Voiles"})
    outcome = apply(crm, proposal)
    assert outcome.outcome == "error" and "looks like Rivandele Voiles" in outcome.message
    assert crm.find("account", name="Rivandel Voiles") == []
