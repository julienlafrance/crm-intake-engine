import json
from datetime import date

import pytest

import dataset
from crm_intake.cli import main

from .helpers import account, loaded_crm, mail


def test_process_apply_and_replay(capsys, monkeypatch):
    crm = loaded_crm()
    monkeypatch.setenv("PAYLOAD", json.dumps(dataset.read("sources/call")))
    command = ["process", "--from-env", "PAYLOAD"]
    assert main(command, crm, lambda *_: dataset.extraction("call")) == 0
    assert "processed, version 1" in capsys.readouterr().out
    assert main(command, crm, None) == 0  # no agent needed: the same content stops at the lock
    assert "Already processed" in capsys.readouterr().out

    (change,) = crm.find("proposal", kind="change_stage")
    assert main(["apply-approved"], crm) == 0
    assert account(crm, "Brumavel")["stage"] == "review"
    crm.update("proposal", change["id"], {"status": "approved"})
    assert main(["apply", change["id"]], crm) == 0
    assert account(crm, "Brumavel")["stage"] == "final_review"


def test_an_automatic_mail_is_dropped_before_any_model(tmp_path, capsys):
    path = tmp_path / "mail.json"
    path.write_text(json.dumps(mail("N", "n@a.example", "Absence", "x", {"Auto-Submitted": "auto-replied"})))
    assert main(["process", "--kind", "mail", str(path)], loaded_crm()) == 0
    assert "dropped before any model: automatic mail" in capsys.readouterr().out


def test_an_unknown_proposal_is_an_error(capsys):
    assert main(["apply", "nowhere"], loaded_crm()) == 1
    assert "CRM error" in capsys.readouterr().err


def test_a_source_is_required():
    with pytest.raises(SystemExit):
        main(["process"], loaded_crm())


def test_coverage_says_why_a_contact_gets_no_reminder(capsys, monkeypatch):
    monkeypatch.setattr("crm_intake.cli.today", lambda: date(2026, 11, 18))
    assert main(["coverage", "--dry-run"], loaded_crm()) == 0
    printed = capsys.readouterr().out
    assert "Already planned: Dorian Escarnel, Coffee with Dorian Escarnel (2026-11-24)" in printed
    assert "Reminder: Léonie Bastérac" in printed
