"""What a source says about an uncertain name waits on the question, and is replayed when the answer is yes."""

from datetime import date

from crm_intake.apply import apply
from crm_intake.intake import Extraction, process_source
from crm_intake.sources import from_mail

from .helpers import (
    DAY,
    account,
    commitment,
    decide,
    entity,
    extraction,
    fact,
    kinds,
    loaded_crm,
    mail,
    note,
    proposal,
    stage,
    suggestion,
)

TEXT = "- Oskerban : QVN est sorti\n- on le met en sommeil"
HEARD = entity("Oskerban", "Oskerban : QVN est sorti", crm_record="Oskervan", level="uncertain")
QVN = entity("QVN", "QVN est sorti", type="investor")


def withdrawal(about):
    quote = "QVN est sorti"
    return fact(about, f"QVN no longer bids for {about}.", quote, type="competitor", linked_entity="QVN")


def dormant(about):
    return stage(about, "dormant", "on le met en sommeil")


def answered(content, text=TEXT, day=DAY, source=None, target="Oskervan"):
    """Process a source, approve the question about `target`, apply it: (crm, message)."""
    crm = loaded_crm()
    process_source(crm, source or note(text, day), lambda *_: Extraction(content))
    question = next(p for p in crm.find("proposal", kind="link_note") if p["account_id"] == account(crm, target)["id"])
    crm.update("proposal", question["id"], {"status": "approved"})
    outcome = apply(crm, question["id"])
    assert outcome.outcome == "applied", outcome.message
    return crm, outcome.message


def test_nothing_is_written_nor_lost_while_the_name_is_uncertain():
    decided = decide(TEXT, extraction([HEARD, QVN], [withdrawal("Oskerban")], [dormant("Oskerban")]))
    question = proposal(decided, "link_note", "Oskervan")
    assert kinds(decided) == [("link_note", "Oskervan")] and decided.facts_create == []
    assert question.text.endswith("If yes: 1 fact replayed, stage dormant proposed.")


def test_yes_writes_the_facts_and_proposes_the_stage_apart():
    crm, _ = answered(extraction([HEARD, QVN], [withdrawal("Oskerban")], [dormant("Oskerban")]))
    oskervan = account(crm, "Oskervan")
    (written,) = crm.find("fact", account_id=oskervan["id"])
    assert written["key"] == "competitor|oskervan|qvn"
    assert written["text"] == "QVN no longer bids for Oskervan."  # the record's name replaces the misheard one
    assert oskervan["stage"] == "qualified"  # confirming a name never moves the deal
    (change,) = crm.find("proposal", kind="change_stage")
    assert change["status"] == "pending" and change["quote"] == "on le met en sommeil"


def test_no_writes_nothing():
    crm = loaded_crm()
    process_source(crm, note(TEXT), lambda *_: Extraction(extraction([HEARD, QVN], [withdrawal("Oskerban")])))
    (question,) = crm.find("proposal")
    crm.update("proposal", question["id"], {"status": "rejected"})
    assert apply(crm, question["id"]).outcome == "ignored"
    assert crm.find("fact", account_id=account(crm, "Oskervan")["id"]) == [] and crm.find("note_link") == []


def test_a_statement_on_the_record_s_name_follows_the_name_that_was_heard():
    """The agent listed "Oskerban" but wrote its fact and stage on "Oskervan", which nobody said."""
    decided = decide(TEXT, extraction([HEARD, QVN], [withdrawal("Oskervan")], [dormant("Oskervan")]))
    waiting = proposal(decided, "link_note", "Oskervan").values["waiting"]
    assert [f["entity"] for f in waiting["facts"]] == ["Oskerban"] == [s["entity"] for s in waiting["stages"]]
    assert decided.facts_create == [] and kinds(decided) == [("link_note", "Oskervan")]


def test_a_statement_on_the_record_s_name_follows_the_alias_that_was_said():
    content = extraction([entity("Talmeric")], [fact("Groupe Talmeric", "The founder stays.", "le fondateur reste")])
    decided = decide("Talmeric : le fondateur reste", content)
    assert [f["text"] for f in decided.facts_create] == ["The founder stays."]


def test_when_both_forms_are_said_each_statement_follows_its_own():
    text = "Oskerban : QVN est sorti. Oskervan : on le met en sommeil"
    content = extraction([HEARD, entity("Oskervan"), QVN], [withdrawal("Oskerban")], [dormant("Oskervan")])
    decided = decide(text, content)
    assert kinds(decided) == [("link_note", "Oskervan"), ("change_stage", "Oskervan")]
    assert len(proposal(decided, "link_note", "Oskervan").values["waiting"]["facts"]) == 1


def test_a_statement_with_no_question_to_wait_on_is_left_out():
    decided = decide("on le met en sommeil", extraction(stages=[dormant("Oskervan")]))
    assert decided.proposals == [] and "is not in the source" in decided.ignored[0].why


def test_an_old_note_moves_no_deal_even_after_the_answer():
    crm, message = answered(extraction([HEARD], stages=[dormant("Oskerban")]), day=date(2026, 6, 1))
    assert crm.find("proposal", kind="change_stage") == [] and "older than the last stage change" in message


def test_a_commitment_waits_too():
    said = commitment("Oskerban", "dans trois mois", "Oskerban : on se rappelle dans trois mois")
    crm, _ = answered(extraction([HEARD | {"quote": said["quote"]}], commitments=[said]), text=said["quote"])
    (task,) = crm.find("proposal", kind="create_task")
    assert '"due_date": "2027-02-18"' in task["plan"] and task["status"] == "pending"


# --- The other company of a fact follows the same rule ------------------------------------------------------

BANK = entity("Quenby Arcour", type="investment_bank", crm_record="Quenby Harcourt", level="uncertain")


def mandate(about, linked, quote):
    return fact(about, "The bank has the mandate.", quote, type="mandate", linked_entity=linked)


def test_a_misheard_bank_never_enters_a_key():
    text = "Tirovane : Quenby Arcour vend"
    content = extraction([entity("Tirovane"), BANK], [mandate("Tirovane", "Quenby Arcour", text)])
    decided = decide(text, content, {"Quenby Arcour": suggestion("Quenby Harcourt")})
    assert decided.fact_keys == [] and decided.proposals == []  # a partner has no question to carry the fact
    assert "Quenby Harcourt?" in next(i.why for i in decided.ignored if i.kind == "fact")


def test_a_misheard_bank_is_confirmed_with_the_question_that_names_it():
    text = "Tirolane : Quenby Arcour vend"
    heard = entity("Tirolane", crm_record="Tirovane", level="uncertain")
    content = extraction([heard, BANK], [mandate("Tirolane", "Quenby Arcour", text)])
    question = proposal(decide(text, content), "link_note", "Tirovane")
    assert '"Quenby Arcour" understood as Quenby Harcourt' in question.text
    crm, message = answered(content, text=text, target="Tirovane")
    assert "1 fact confirmed, 0 created" in message  # the known mandate, not a second one
    assert len(crm.find("fact", account_id=account(crm, "Tirovane")["id"])) == 1


def test_a_company_outside_the_crm_keeps_its_own_name():
    text = "Tirovane : Zorvane Papier a fait une offre"
    offer = fact("Tirovane", "Zorvane Papier made an offer.", text, type="competitor", linked_entity="Zorvane Papier")
    assert decide(text, extraction([entity("Tirovane")], [offer])).fact_keys == ["competitor|tirovane|zorvane papier"]


def test_the_agent_s_failed_checks_are_shown():
    guess = suggestion("Oskervan") | {"failed_checks": ["record not read during this run"]}
    question = decide(TEXT, extraction([HEARD]), {"Oskerban": guess}).proposals[0]
    assert question.level == "uncertain" and question.failed_checks == ["record not read during this run"]


def test_a_figure_that_contradicts_the_account_is_proposed_after_the_answer():
    text = "Oskerban : 52 M€ de ventes"
    revenue = fact("Oskerban", "Revenue is 52 million.", text, type="figure", indicator="revenue", value=52e6)
    crm, message = answered(extraction([HEARD | {"quote": text}], [revenue]), text=text)
    (update,) = crm.find("proposal", kind="update_field")
    assert "field update proposed separately" in message and update["quote"] == text
    assert account(crm, "Oskervan")["revenue"] == 46_000_000


def test_a_stage_held_from_a_colleague_s_mail_survives_the_answer():
    message = mail("Elvire Quillerac", "elvire.quillerac@alderquay.example", "Oskerban", "on le met en sommeil")
    crm, _ = answered(
        extraction([HEARD | {"quote": "Oskerban"}], stages=[dormant("Oskerban")]), source=from_mail(message)
    )
    assert len(crm.find("proposal", kind="change_stage")) == 1
