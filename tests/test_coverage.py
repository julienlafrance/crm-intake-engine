"""The reminder rule: strict thresholds, planned activity, and no reminder twice."""

from datetime import date

import pytest

from crm_intake.coverage import DUE, PLANNED, REMINDED, REMINDER, THRESHOLDS, overdue_contacts, run_coverage

from .helpers import contact, loaded_crm

TODAY = date(2026, 11, 18)


def silent(days, rank="A", number=1):
    last = date.fromordinal(TODAY.toordinal() - days).isoformat()
    return {"id": f"c{number}", "name": f"C{number}", "rank": rank, "last_contact": last}


def task(due, closed=False, kind="follow_up"):
    return {"contact_id": "c1", "subject": "Lunch", "due_date": due, "closed": closed, "kind": kind}


def states(contacts, tasks=(), events=()):
    return [(o.contact["name"], o.state) for o in overdue_contacts(contacts, tasks, events, THRESHOLDS, TODAY)]


@pytest.mark.parametrize("rank, limit", THRESHOLDS.items())
def test_a_threshold_is_strict(rank, limit):
    assert states([silent(limit, rank)]) == [] and states([silent(limit + 1, rank)]) == [("C1", DUE)]


def test_the_longest_silence_comes_first():
    assert [n for n, _ in states([silent(40, number=1), silent(95, "B", 2), silent(60, number=3)])] == [
        "C2",
        "C3",
        "C1",
    ]


def test_no_rank_or_no_date_is_left_out():
    assert states([silent(500, None), {**silent(500), "last_contact": None}]) == []


@pytest.mark.parametrize(
    "planned, state",
    [
        (task("2026-11-18"), PLANNED),
        (task("2026-11-17"), DUE),  # overdue is not planned
        (task(None), DUE),
        (task("2026-12-01", closed=True), DUE),
        (task("2026-11-18", kind=REMINDER), REMINDED),  # our own reminder is not a plan
    ],
)
def test_what_counts_as_planned(planned, state):
    assert states([silent(50)], [planned]) == [("C1", state)]


def test_an_event_later_today_counts_whatever_the_hour():
    event = {"contact_id": "c1", "subject": "Call", "date": "2026-11-18T07:00:00.000+0000"}
    assert states([silent(50)], events=[event]) == [("C1", PLANNED)]


def test_running_twice_creates_nothing_twice():
    crm = loaded_crm()
    first = run_coverage(crm, TODAY)
    longest_first = ["Léonie Bastérac", "Sixte Talmeric", "Yanis Oskervan", "Colombe Rocquevert"]
    assert first.names(DUE) == [*longest_first, "Maëlle Darvigeon", "Ophélie Saulneret"]
    assert first.names(PLANNED) == ["Dorian Escarnel"]
    assert len(first.created) == 6
    reminders = crm.find("task", kind=REMINDER)
    second = run_coverage(crm, TODAY)
    assert second.created == [] and crm.find("task", kind=REMINDER) == reminders
    assert second.names(REMINDED) == first.names(DUE)


def test_a_contact_met_again_loses_the_flag():
    crm = loaded_crm()
    run_coverage(crm, TODAY)
    maelle = contact(crm, "Maëlle Darvigeon")
    assert maelle["coverage"] == DUE
    crm.update("contact", maelle["id"], {"last_contact": TODAY.isoformat()})
    run_coverage(crm, TODAY)
    assert contact(crm, "Maëlle Darvigeon")["coverage"] is None


def test_a_dry_run_writes_nothing():
    crm = loaded_crm()
    before = crm.find("task"), crm.find("contact")
    assert run_coverage(crm, TODAY, dry_run=True).overdue
    assert (crm.find("task"), crm.find("contact")) == before
