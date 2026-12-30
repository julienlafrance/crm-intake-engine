# crm-intake-engine

Calls, notes and mails go in; the CRM gets the facts that are certain, and a person gets questions about the rest.

Relationship teams learn most of what matters in calls, mails and meeting notes, and little of it reaches the CRM.
Here, a Claude agent reads each source and proposes; a deterministic Python engine checks every quote, resolves
names, removes duplicates and decides what may be written without asking.

```mermaid
flowchart LR
    S["call, note or mail"] --> L{"lock:<br/>seen before?"}
    L -- yes --> X["stop, no model call"]
    L -- no --> A["agent<br/>read-only tools"]
    A -- "extraction, with quotes" --> P["plan()<br/>deterministic"]
    P -- "certain and reversible" --> W["written: note, facts,<br/>last contact"]
    P -- "uncertain, or moves a deal" --> Q["proposed to a person"]
    P -- "no quote, no proof" --> I["left out, with the reason"]
    Q -- approved --> C["checked again, applied"]
```

## Try it

```bash
git clone https://github.com/julienlafrance/crm-intake-engine && cd crm-intake-engine
make install    # needs uv; it fetches Python if there is none
make demo       # offline: no account, no key; about a second
make test
```

The demo runs a call, a note and a booby-trapped mail through the engine, on an invented investment fund and a CRM
in memory. **Its extractions are hand-written: it exercises the deterministic half, and the agents are not run.** It
prints what is written, proposed and left out, approves two proposals, rejects one, delivers the call a second time,
and fails if anything differs from [demo/expected.txt](demo/expected.txt). From the call:

```text
Written without asking:
  ...
  - known fact confirmed: Hestrival Optique: Independent opticians keep joining purchasing groups.
      quote: les opticiens indépendants continuent de rejoindre des centrales d'achat
Proposed, waiting for a person:
  ...
  - [link_note] is "Oscar Vane" Oskervan? Link the note to it? If yes: 2 facts replayed, stage review proposed.
      quote: j'ai visité Oscar Vane mardi
Left out:
  ...
  - fact "Hestrival expects an EBITDA of EUR 19 million.": its quote is not in the source
      quote: Hestrival annonce dix-neuf millions d'EBITDA
```

## What is checked, and how

| Claim | Evidence |
|---|---|
| The engine gives the recorded result on the three sources | `make demo` compares its whole output |
| A source delivered eight times at once is processed once | [tests/test_intake.py](tests/test_intake.py), eight threads |
| Removing any of 16 rules makes the tests fail | `make mutants` breaks them one at a time |
| Memory and Salesforce clients leave the same records | [tests/test_crm.py](tests/test_crm.py), against a fake Salesforce |
| Quality, cost and speed of the agents | **not measured** |
| Behaviour on a real Salesforce or Kestra | **not measured** |

`make demo-live` runs the real agents on the same sources (Anthropic API key needed, billed) and records their raw
answers. It has only been run against a stand-in for the API client; see [docs/evaluation.md](docs/evaluation.md).

## Design decisions

**The agents have no tool to write with.** Whatever a mail tells the model, the most it can do is read. The list of
tools is closed in code, not in the prompt: [agents/tools.py](src/crm_intake/agents/tools.py),
`test_the_agent_has_no_way_to_write`.

**Evidence is checked mechanically.** Each element quotes the source; an element whose quote is not there word for
word is dropped. The agent's own "verified" counts only if it read the record during the run and cites something from
it: [extraction.py](src/crm_intake/extraction.py), [agents/extract.py](src/crm_intake/agents/extract.py),
`test_a_claim_without_evidence_is_uncertain`.

**A look-alike is a question, never a link.** Speech recognition turns "Oskervan" into "Oscar Vane". Only an equal
name, an alias, a mail address or a registry number proves a record. What was said about an uncertain name waits
inside the question and is replayed if the answer is yes: [planning/names.py](src/crm_intake/planning/names.py),
[planning/questions.py](src/crm_intake/planning/questions.py),
`test_even_a_near_identical_name_is_only_a_question`.

**The CRM itself refuses duplicates.** Sources, structured facts, proposals and new records carry unique keys, so a
race or a replay cannot duplicate them even if the code is wrong: [keys.py](src/crm_intake/keys.py),
`test_simultaneous_deliveries_are_processed_once`.

**Reversibility decides who acts.** A note, a fact or a contact date is written; a creation, a link on an uncertain
name or a stage change is proposed; sending anything to a contact is not possible at all:
[planning/decide.py](src/crm_intake/planning/decide.py), `test_a_stage_is_never_written_by_the_intake`.

## Reading the code

Start with [planning/decide.py](src/crm_intake/planning/decide.py): `plan()` is a pure function, from an extraction to
a decision. Then [intake.py](src/crm_intake/intake.py) for the path of a source, and
[tests/test_questions.py](tests/test_questions.py) for the hardest rule.

```text
src/crm_intake/   the engine: sources, planning, apply, agents, crm (memory and Salesforce)
dataset/          the invented fund: records, sources, hand-written extractions
demo/             the offline demo, its expected output, and the live variant
integrations/     Salesforce schema and Kestra flows, not covered by the demo
tests/  tools/    the tests, and the script that breaks the rules
docs/             architecture, decisions, evaluation
```

## Limitations

- The integrations were checked statically and against a fake; nothing was deployed from this repository. What was
  and was not checked is in [integrations/README.md](integrations/README.md).
- Sources are in French, because due dates are computed from French expressions ("dans cinq semaines"). With the same
  sources in English, the decisions are the same and the due dates are missing: `tests/test_language.py`.
- A subtle misreading with a genuine quote passes the mechanical checks. The person who validates sees the quote and,
  for a call, a link to the second it was said.
- Names, companies, phone numbers and registry entries are invented; [dataset/README.md](dataset/README.md) says how,
  and what was not verified.

## Origin

Built as a technical exercise for an investment firm.

I built the project in autumn 2026 with coding agents working under my direction, and reworked it for
publication in December 2026 in the same way.

Released under the [MIT licence](LICENSE).
