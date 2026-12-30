"""The agents without a model: what they can do, what they are sent, and how their claims are checked."""

import inspect
import json
from types import SimpleNamespace

import anthropic
import pytest
from anthropic.lib.streaming import BetaMessageStream
from anthropic.lib.tools import BetaStreamingToolRunner, ToolError

from crm_intake.agents import AgentError, AgentExtractor, ReadTools
from crm_intake.agents.extract import verified_level
from crm_intake.agents.runner import api_schema
from crm_intake.agents.tools import TOOL_NAMES, Read
from crm_intake.crm import MemoryCrm
from crm_intake.extraction import contract
from crm_intake.intake import process_source

from .helpers import entity, extraction, fact, loaded_crm, note, snapshot

# --- Tools ------------------------------------------------------------------------------------------------


def test_the_agent_has_no_way_to_write():
    """The list is closed, and every tool leaves the CRM as it found it."""
    assert TOOL_NAMES == ("search_companies", "search_people", "read_record", "list_people")
    crm = snapshot()
    before = json.dumps([crm.accounts, crm.contacts, crm.facts])
    tools = ReadTools(crm)
    for name in TOOL_NAMES:
        tools.call(name, "Tirovane")
    assert json.dumps([crm.accounts, crm.contacts, crm.facts]) == before
    assert not any(isinstance(value, MemoryCrm) for value in vars(tools).values())


@pytest.mark.parametrize("name", ["delete_record", "update_field", "__init__"])
def test_a_tool_outside_the_list_fails(name):
    read = ReadTools(snapshot()).call(name, "Tirovane")
    assert read.failed and "unknown tool" in read.text


@pytest.mark.parametrize(
    "heard, record", [("Oskerban", "Oskervan"), ("Brumabelle", "Brumavel"), ("Oscar Vane", "Oskervan")]
)
def test_a_search_finds_the_record_behind_a_misheard_name(heard, record):
    assert record in ReadTools(snapshot()).call("search_companies", heard).text


def test_a_last_name_alone_returns_everyone():
    tools = ReadTools(snapshot())
    found = tools.call("search_people", "Rocquevert").text
    assert "Colombe Rocquevert" in found and "Gaëtan Rocquevert" in found
    several = tools.call("read_record", "Rocquevert")
    assert several.record is None and "Several records" in several.text


def test_a_record_is_read_with_its_facts():
    read = ReadTools(snapshot()).call("read_record", "Tirovane")
    assert read.record == "Tirovane" and "Quenby Harcourt has the mandate" in read.text
    assert "hubs and brakes" in read.evidence and "prospect" not in read.evidence
    close = ReadTools(snapshot()).call("read_record", "Tirolane")
    assert close.record == "Tirovane" and close.text.startswith("To confirm")


# --- The level of a match ---------------------------------------------------------------------------------

LINEN = "Commercial laundry Washes linen for hotels and clinics"
CARD = Read("read_record", "Oskervan", "", f"Oskervan (prospect, stage qualified); {LINEN}", "Oskervan", LINEN)


def claim(justification="The record speaks of linen for hotels.", level="verified"):
    return entity("Oscar Vane", crm_record="Oskervan", level=level, justification=justification)


def test_verified_is_earned_by_a_read_that_is_cited():
    assert verified_level(claim(), [CARD], proven=False) == ("verified", [])


@pytest.mark.parametrize(
    "entity_, reads, failed",
    [
        (claim(), [], "record not read"),
        (claim(), [Read("read_record", "Tirovane", "", LINEN, "Tirovane", LINEN)], "record not read"),
        (claim("The names look the same."), [CARD], "cites nothing"),
        (claim("It is the same prospect, already qualified."), [CARD], "cites nothing"),  # true of many records
        (claim("Oskervan is Oscar Vane."), [CARD], "cites nothing"),  # the name itself is no evidence
        (claim(level="uncertain"), [CARD], "judged uncertain"),
    ],
)
def test_a_claim_without_evidence_is_uncertain(entity_, reads, failed):
    level, checks = verified_level(entity_, reads, proven=False)
    assert level == "uncertain" and any(failed in check for check in checks)


def test_a_proven_name_needs_no_read():
    assert verified_level(claim(""), [], proven=True) == ("verified", [])


# --- One run, on a stand-in for the client ----------------------------------------------------------------


def block(kind, **fields):
    return SimpleNamespace(type=kind, **fields)


def reply(*blocks, stop="end_turn"):
    usage = SimpleNamespace(
        input_tokens=10, output_tokens=5, cache_read_input_tokens=100, cache_creation_input_tokens=0
    )
    message = SimpleNamespace(content=list(blocks), stop_reason=stop, usage=usage)
    message.to_param = lambda: {"role": "assistant", "content": [vars(b) for b in blocks]}
    return message


def answer(content):
    return reply(block("text", text=json.dumps(content)))


def asks(tool, name):
    return reply(block("tool_use", id="1", name=tool, input={"name": name, "why": "check"}), stop="tool_use")


class FakeRunner:
    """The SDK's loop: yields each reply, and runs the tools it asks for."""

    def __init__(self, client, tools, max_iterations):
        self.client, self.tools, self.left, self.results = client, {t.name: t for t in tools}, max_iterations, None

    def __iter__(self):
        while self.left:
            self.left -= 1
            self.message, self.results = self.client.replies.pop(0), None
            yield SimpleNamespace(get_final_message=lambda: self.message)
            if self.message.stop_reason != "tool_use":
                return
            self.generate_tool_call_response()

    def generate_tool_call_response(self):
        if self.results is None:
            self.results = {"role": "user", "content": [self.result(b) for b in self.message.content]}
            self.client.results.append(self.results["content"])
        return self.results

    def result(self, call):
        try:
            return {"tool_use_id": call.id, "content": self.tools[call.name].call(call.input)}
        except ToolError as error:
            return {"tool_use_id": call.id, "content": error.content, "is_error": True}


class FakeClient:
    def __init__(self, *replies):
        self.replies, self.requests, self.results = list(replies), [], []
        self.beta = SimpleNamespace(messages=SimpleNamespace(tool_runner=self.tool_runner))

    def tool_runner(self, **request):
        self.requests.append(request)
        return FakeRunner(self, request["tools"], request["max_iterations"])


TEXT = "Oskerban lave le linge des hôtels"
GOOD = extraction(
    [entity("Oskerban", TEXT, crm_record="Oskervan", level="verified", justification="Washes linen for hotels.")],
    [fact("Oskerban", "Oskerban works for hotels.", TEXT)],
)


def test_a_run_reads_then_answers_and_the_engine_asks():
    client = FakeClient(asks("read_record", "Oskervan"), answer(GOOD))
    extractor, crm = AgentExtractor(client, "model-x"), loaded_crm()
    result = process_source(crm, note(TEXT), extractor)
    (question,) = result.plan.proposals
    assert (question.kind, question.target, question.level) == ("link_note", "Oskervan", "verified")
    assert result.plan.facts_create == []  # verified by the agent is still a question
    run = extractor.last_run
    assert (run.model, run.turns, run.attempts, run.usage["cache_read_input_tokens"]) == ("model-x", 2, 1, 200)
    assert "linen for hotels" in client.results[0][0]["content"]


def test_what_the_model_is_sent():
    client = FakeClient(answer(GOOD))
    AgentExtractor(client)(note(TEXT), None, snapshot())
    (request,) = client.requests
    lists, source = request["messages"][0]["content"]
    assert "- Oskervan (prospect)" in lists["text"] and TEXT in source["text"]
    tools = [t.to_dict() for t in request["tools"]]
    assert [t["name"] for t in tools] == list(TOOL_NAMES)
    marks = [request, *request["system"], lists, source, *tools]
    assert sum("cache_control" in part and part["cache_control"] is not None for part in marks) == 4
    assert "cache_control" not in source


def test_the_request_fits_the_installed_sdk():
    """The stand-in accepts anything; the real method does not. Nothing is sent."""
    client = FakeClient(answer(GOOD))
    AgentExtractor(client)(note(TEXT), None, snapshot())
    real = anthropic.Anthropic(api_key="none").beta.messages.tool_runner
    inspect.signature(real).bind(**client.requests[0])
    runner = real(**client.requests[0])
    assert isinstance(runner, BetaStreamingToolRunner) and callable(runner.generate_tool_call_response)
    assert callable(BetaMessageStream.get_final_message)


def test_a_refused_answer_is_retried_once_with_the_reason():
    unknown = extraction([entity("Oskerban", TEXT, crm_record="Oskerban SA", level="uncertain")])
    client = FakeClient(answer(unknown), answer(GOOD))
    extractor = AgentExtractor(client)
    extractor(note(TEXT), None, snapshot())
    assert extractor.last_run.attempts == 2
    assert 'there is no CRM record "Oskerban SA"' in client.requests[1]["messages"][-1]["content"]
    with pytest.raises(AgentError, match="refused twice"):
        AgentExtractor(FakeClient(answer(unknown), answer(unknown)))(note(TEXT), None, snapshot())


@pytest.mark.parametrize(
    "replies, error",
    [
        ([asks("read_record", "Oskervan")] * 20, "no answer within"),
        ([reply(stop="refusal")], "declined"),
        ([reply(block("text", text="Sure!"))] * 2, "unreadable answer"),
    ],
)
def test_no_usable_answer_writes_nothing_and_releases_the_source(replies, error):
    crm = loaded_crm()
    with pytest.raises(AgentError, match=error):
        process_source(crm, note(TEXT), AgentExtractor(FakeClient(*replies)))
    assert crm.find("proposal") == [] and crm.find("note") == [] and crm.find("source")[0]["content_hash"] is None


def test_the_schema_sent_keeps_the_fields_and_drops_what_the_api_refuses():
    sent = json.dumps(api_schema(contract()))
    assert not any(f'"{word}"' in sent for word in ("minimum", "maximum", "allOf", "$schema"))
    assert api_schema(contract())["$defs"]["entity"]["required"] == contract()["$defs"]["entity"]["required"]
