"""The demonstrations themselves: the offline one fails when it must, the live one records what it got."""

import json

import dataset
from demo import live, run

from .test_agents import FakeClient, answer, asks, block, reply


def test_the_demo_gives_the_recorded_output(capsys):
    assert run.main([]) == 0
    printed = capsys.readouterr().out
    assert "Hand-written extractions" in printed and "The agents are not run" in printed


def test_the_demo_fails_when_the_engine_changes(monkeypatch, capsys):
    monkeypatch.setattr("crm_intake.planning.names.Names.said", lambda *_: False)
    assert run.main([]) == 1
    assert "FAILED" in capsys.readouterr().err


def test_a_live_run_is_recorded_and_compared(tmp_path, capsys):
    """With a stand-in for the client that answers the hand-written extractions."""
    replies = [answer(dataset.extraction(name).content) for name in ("call", "note", "mail")]
    client = FakeClient(asks("read_record", "Oskervan"), *replies)
    assert live.main(client, tmp_path) == 0
    (folder,) = tmp_path.iterdir()
    saved = json.loads((folder / "call.json").read_text())
    assert saved["usage"]["input_tokens"] == 20 and saved["reads"][0]["record"] == "Oskervan"
    assert saved["output"] == dataset.extraction("call").content
    assert "missing" not in capsys.readouterr().out


def test_a_live_failure_is_not_hidden(tmp_path, capsys):
    client = FakeClient(*[reply(block("text", text="no JSON"))] * 6)
    assert live.main(client, tmp_path) == 1
    assert capsys.readouterr().out.count("the agent failed") == 3
