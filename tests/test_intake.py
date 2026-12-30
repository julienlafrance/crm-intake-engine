"""Processing a source: once, whatever happens."""

import copy
import threading

import pytest

import dataset
from crm_intake.apply import apply
from crm_intake.crm import CrmError
from crm_intake.intake import PROCESSING, Extraction, process_source
from crm_intake.sources import from_call, from_mail

from .helpers import account, contact, entity, extraction, fact, loaded_crm, mail, note, person, stage

CALL = dataset.read("sources/call")


class Agent:
    """Stands for the model: returns a prepared extraction and counts its calls."""

    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer or dataset.extraction("call"), error, 0

    def __call__(self, source, crm, snapshot):
        self.calls += 1
        if self.error:
            raise self.error
        return copy.deepcopy(self.answer)


def run(crm, agent, payload=CALL):
    return process_source(crm, from_call(payload), agent, dataset.look_up)


def counts(crm):
    return {table: len(crm.find(table)) for table in ("note", "note_link", "fact", "proposal", "task", "source")}


def test_a_source_replayed_calls_no_model_and_writes_nothing():
    crm, agent = loaded_crm(), Agent()
    assert run(crm, agent).status == "processed"
    after_one = counts(crm)
    replayed = run(crm, agent, {**CALL, "started_at": "2026-12-24T09:00:00Z"})  # redelivered another day
    assert replayed.status == "already_processed" and agent.calls == 1
    assert counts(crm) == after_one and after_one["proposal"] == 4


def test_simultaneous_deliveries_are_processed_once():
    crm, agent, results = loaded_crm(), Agent(), []
    start = threading.Barrier(8)

    def deliver():
        start.wait()
        results.append(run(crm, agent).status)

    threads = [threading.Thread(target=deliver) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["already_processed"] * 7 + ["processed"]
    assert agent.calls == 1 and counts(crm)["note"] == 1


def test_a_failure_releases_the_source():
    crm = loaded_crm()
    with pytest.raises(RuntimeError):
        run(crm, Agent(error=RuntimeError("the API is down")))
    assert crm.find("source")[0]["content_hash"] is None
    assert run(crm, Agent()).status == "processed"


class Outage:
    """Lets `writes` writes through to a CRM, then fails once."""

    def __init__(self, crm, writes):
        self.crm, self.left = crm, writes

    def __getattr__(self, name):
        method = getattr(self.crm, name)
        if name not in ("create", "update", "upsert"):
            return method

        def write(*args):
            self.left -= 1
            if self.left == -1:
                raise CrmError("the CRM is down")
            return method(*args)

        return write


@pytest.mark.parametrize("name", ["call", "note", "mail"])
def test_a_failure_at_any_write_leaves_no_duplicate_after_a_retry(name):
    def intake(crm):
        return process_source(crm, dataset.source(name), Agent(dataset.extraction(name)), dataset.look_up)

    clean = loaded_crm()
    intake(clean)
    failures = 0
    while True:
        crm = loaded_crm()
        outage = Outage(crm, failures)
        try:
            intake(outage)
            break
        except CrmError:
            assert intake(crm).status == "processed"
            assert counts(crm) == counts(clean), f"after a failure at write {failures + 1}"
            failures += 1
    assert failures >= 6  # every write of the run was made to fail once


def test_a_killed_process_leaves_one_note():
    """Killed between two writes: no handler runs, the lock stays until it expires."""
    crm = loaded_crm()

    class Killed(BaseException):
        pass

    def killed(table, *_):
        raise Killed

    crm.upsert = killed  # the first structured fact, after the note
    with pytest.raises(Killed):
        run(crm, Agent())
    del crm.upsert
    next(iter(crm._rows["source"].values()))["modified_at"] = "2020-01-01T00:00:00+00:00"
    assert run(crm, Agent()).status == "processed" and counts(crm)["note"] == 1


def test_a_crash_leaves_a_lock_that_expires():
    crm, agent = loaded_crm(), Agent()
    source = from_call(CALL)
    lock = {"key": source.identity, "content_hash": PROCESSING + source.content_hash}
    crm.create("source", lock)
    assert run(crm, agent).status == "already_processed"  # a recent lock: someone is working on it
    row = next(iter(crm._rows["source"].values()))
    row["modified_at"] = "2020-01-01T00:00:00+00:00"
    assert run(crm, agent).status == "processed"


def test_a_new_version_adds_what_is_new_and_retires_what_is_gone():
    crm = loaded_crm()
    first = run(crm, Agent())
    changed = dataset.extraction("call")
    changed.content["stage_suggestions"].pop()  # Brumavel no longer moves
    changed.content["entities"].append(person("Mahaut Trégarvan", "Mahaut Trégarvan nous attend"))
    promise = {"entity": "Mahaut Trégarvan", "expression": "à la rentrée", "action": "first_contact", "topic": "x"}
    changed.content["commitments"].append({**promise, "quote": "Mahaut Trégarvan nous attend à la rentrée"})
    line = {"speaker": "", "text": "Mahaut Trégarvan nous attend à la rentrée."}
    second = run(crm, Agent(changed), {**CALL, "transcript": [*CALL["transcript"], line]})
    assert second.version == 2 and len(second.written.proposals) == 1 and len(second.written.already_proposed) == 3
    (gone,) = crm.find("proposal", status="obsolete")
    assert gone["kind"] == "change_stage" and gone["name"] in second.written.obsolete
    assert first.written.note_id == second.written.note_id and counts(crm)["note"] == 1


def test_a_source_about_nothing_we_know_writes_nothing_but_its_lock():
    crm = loaded_crm()
    result = process_source(crm, note("Rien à signaler"), Agent(Extraction(extraction())))
    assert result.status == "nothing_relevant"
    assert crm.find("note") == [] and len(crm.find("source")) == 1


def test_two_colleagues_forward_the_same_newcomer():
    """Two mails, two sources, one pending creation."""
    crm = loaded_crm()
    newcomer = Extraction(extraction([person("Ilan Verdorgne", company="Tirovane")]))
    for subject in ("Un", "Deux"):
        message = mail("Elvire Quillerac", "elvire.quillerac@alderquay.example", subject, "Ilan Verdorgne, Tirovane")
        result = process_source(crm, from_mail(message), Agent(newcomer))
    assert len(crm.find("proposal", kind="create_contact")) == 1
    assert list(result.written.proposed_elsewhere.values()) == ["P-0001"]


def test_a_known_sender_is_logged_once():
    crm = loaded_crm()
    message = mail("Mahaut Trégarvan", "mahaut.tregarvan@tirovane.example", "Bonjour", "Mahaut Trégarvan")
    process_source(crm, from_mail(message), Agent(Extraction(extraction([person("Mahaut Trégarvan")]))))
    (logged,) = crm.find("task", kind="mail")
    assert logged["closed"] and logged["contact_id"] == contact(crm, "Mahaut Trégarvan")["id"]
    assert contact(crm, "Mahaut Trégarvan")["last_contact"] == "2026-11-18"


def test_every_proposal_says_where_to_check_it():
    crm = loaded_crm()
    run(crm, Agent())
    (change,) = crm.find("proposal", kind="change_stage")
    assert (change["source_url"], change["spoken_at"]) == ("https://recordings.example/demo-0001?t=82", "1:22")
    assert change["quote"] == "Brumavel passe en revue finale"
    assert crm.get("note", change["note_id"])["title"] == "2026-11-18 Call: Sandriac (Maëlle Darvigeon)"


def test_a_stage_is_never_written_by_the_intake():
    crm = loaded_crm()
    run(crm, Agent())
    assert account(crm, "Brumavel")["stage"] == "review"
    said = Extraction(extraction([], stages=[stage("Brumavel", "won", "Brumavel avance")]))
    process_source(crm, note("Brumavel avance"), Agent(said))
    assert account(crm, "Brumavel")["stage"] == "review"


def test_a_fact_carries_the_evidence_a_person_needs_to_check_it():
    """No one validates a fact, so it keeps its quote and the second it was said."""
    crm = loaded_crm()
    run(crm, Agent())
    offer = crm.find("fact", key="competitor|brumavel|solvarent capital")[0]
    assert offer["quote"] == "dont celle de Solvarent"
    assert (offer["source_url"], offer["spoken_at"]) == ("https://recordings.example/demo-0001?t=69", "1:09")
    confirmed = next(f for f in crm.find("fact", type="market") if f["last_confirmed"] == "2026-11-18")
    assert confirmed["quote"].startswith("les opticiens indépendants") and confirmed["spoken_at"] == "0:56"


@pytest.mark.parametrize("name, account_name", [("call", "Oskervan"), ("note", "Rivandel Voiles")])
def test_a_fact_written_by_an_approval_carries_its_evidence_too(name, account_name):
    crm = loaded_crm()
    process_source(crm, dataset.source(name), Agent(dataset.extraction(name)), dataset.look_up)
    for proposal in crm.find("proposal", status="pending"):
        crm.update("proposal", proposal["id"], {"status": "approved"})
        apply(crm, proposal["id"])
    facts = crm.find("fact", account_id=account(crm, account_name)["id"])
    assert facts and all(f["quote"] in dataset.source(name).text for f in facts)
    assert all(bool(f["spoken_at"]) == (name == "call") for f in facts)


def test_the_period_and_unit_of_a_figure_are_kept():
    crm = loaded_crm()
    text = "Hestrival : 30 M€ de dette fin 2026"
    debt = fact("Hestrival", "Debt.", text, type="figure", indicator="debt", value=30e6, unit="EUR", period="2026")
    process_source(crm, note(text), Agent(Extraction(extraction([entity("Hestrival")], [debt]))))
    (written,) = crm.find("fact", type="figure")
    assert (written["period"], written["unit"]) == ("2026", "EUR")
