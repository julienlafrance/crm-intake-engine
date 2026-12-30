# crm-intake-engine

[![CI](https://github.com/julienlafrance/crm-intake-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/julienlafrance/crm-intake-engine/actions/workflows/ci.yml)

Calls, notes and mails go in. The CRM gets the facts that quote their source and name a proven company; a person gets
questions about the rest.

A Claude agent reads each source and proposes; a deterministic Python engine checks every quote, resolves
names, removes duplicates and decides what may be written without asking.

```mermaid
flowchart LR
    S["call, note or mail"] --> L{"lock:<br/>seen before?"}
    L -- yes --> X["stop, no model call"]
    L -- no --> A["agent<br/>read-only tools"]
    A -- "extraction, with quotes" --> P["plan()<br/>deterministic"]
    P -- "quoted, proven, easy to correct" --> W["written: note, facts,<br/>last contact, mail log"]
    P -- "uncertain, or moves a deal" --> Q["proposed to a person"]
    P -- "no quote, no proof" --> I["left out, with the reason"]
    Q -- approved --> C["checked again, applied"]
```

## Try it

```bash
git clone https://github.com/julienlafrance/crm-intake-engine && cd crm-intake-engine
make install    # needs uv; it fetches Python if there is none
make demo       # offline: no account, no key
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
| A new source delivered eight times at once is processed once | [tests/test_intake.py](tests/test_intake.py), eight threads, CRM in memory |
| An intake that fails at any of its writes leaves no duplicate after a retry | same file, each write failed in turn |
| Removing any of 23 rules makes the tests fail | `make mutants` breaks them one at a time |
| Memory and Salesforce clients leave the same records, links included | [tests/test_crm.py](tests/test_crm.py), against a fake Salesforce |
| Quality, cost and speed of the agents on this dataset | **not measured** (see [Origin](#origin)) |
| Behaviour of this rewrite on a real Salesforce or Kestra | **not measured** (see [Origin](#origin)) |

`make demo-live` runs the real agents on the same sources (Anthropic API key needed, billed) and records their raw
answers. It has only been run against a stand-in for the API client; see [docs/evaluation.md](docs/evaluation.md).

## Design decisions

**The agents have no tool to write with.** Whatever a mail tells the model, its tools only read, and their list is closed
in code, not in the prompt. Its answer still leads to writes: a mail that fools it can add a note, facts with their
quotes, and proposals. It cannot move a deal by itself. See [agents/tools.py](src/crm_intake/agents/tools.py),
`test_the_agent_has_no_way_to_write` and `test_an_agent_that_obeys_in_silence_still_moves_no_deal`.

**Evidence is checked mechanically.** Each element quotes the source; an element whose quote is not there, in whole
words and in order, is dropped. The agent's own "verified" counts only if it read the record during the run and cites
its sector, its description or a known fact. See [extraction.py](src/crm_intake/extraction.py),
[agents/extract.py](src/crm_intake/agents/extract.py) and `test_a_claim_without_evidence_is_uncertain`.

**A look-alike is a question, never a link.** Speech recognition turns "Oskervan" into "Oscar Vane". Only an equal
name, an alias, a mail address or a registry number proves a record. A first name proves a person only within a proven
company, and a full name does not if the source gives another company. What was said about an uncertain company waits
inside the question and is replayed if the answer is yes; about an uncertain person, it is left out with the reason.
See [planning/names.py](src/crm_intake/planning/names.py),
[planning/questions.py](src/crm_intake/planning/questions.py),
`test_even_a_near_identical_name_is_only_a_question` and `test_a_first_name_or_another_company_writes_nothing`.

**The CRM itself refuses duplicates.** Sources, structured facts, proposals, and new accounts and contacts carry unique
keys, so a race cannot duplicate them even if the code is wrong. Notes, tasks and free-text facts have none: the engine
looks for them before writing. See [keys.py](src/crm_intake/keys.py),
`test_simultaneous_deliveries_are_processed_once` and
`test_a_failure_at_any_write_leaves_no_duplicate_after_a_retry`.

**What is hard to undo is left to a person.** Notes, facts, contact dates and the log of a mail are written, because a
person can correct them by hand; there is no undo command. A creation, a link on an uncertain name, a stage change, a
figure that contradicts the account or a follow-up task is proposed, and an approval is refused if the stage or the
figure has changed since. Nothing can be sent to a contact. See
[planning/decide.py](src/crm_intake/planning/decide.py), [apply.py](src/crm_intake/apply.py),
`test_a_stage_is_never_written_by_the_intake` and `test_a_stage_changed_meanwhile_is_not_overwritten`.

## Reading the code

Start with [planning/decide.py](src/crm_intake/planning/decide.py): `plan()` is a pure function, from an extraction to
a decision. Then [intake.py](src/crm_intake/intake.py) for the path of a source, and
[tests/test_questions.py](tests/test_questions.py) for the hardest rule.

```text
src/crm_intake/   the engine: sources, planning, apply, agents, crm (memory and Salesforce); coverage.py, a separate
                  rule that creates reminders for contacts silent for too long
dataset/          the invented fund: records, sources, hand-written extractions
demo/             the offline demo, its expected output, and the live variant
integrations/     Salesforce schema and Kestra flows, not covered by the demo
tests/  tools/    the tests, and the script that breaks the rules
docs/             architecture, decisions, evaluation
```

## Limitations

- The integrations were checked statically and against a fake; nothing was deployed from this repository. What was
  and was not checked is in [integrations/README.md](integrations/README.md).
- Sources are in French, because due dates are computed from French expressions ("dans cinq semaines"). With the
  quotes translated into English, the decisions are the same and the due dates are missing: `tests/test_language.py`.
- A misreading with a genuine quote passes the checks: they compare words, not meaning. A proposal is then seen by a
  person. **A fact is not**: it is written at once, with its quote and, for a call, a link to the second it was said, and
  stays wrong until someone looks.
- Facts from outside are not treated apart: a mail from a stranger can record one on any company it names.
- Legal words are removed from names, so "Escarnel Industries" and "Groupe Escarnel" are the same company to the engine.
- A forecast is not told from an actual figure. Either one, when it contradicts the account, is proposed with its period.
- Names, companies, phone numbers and registry entries are invented; [dataset/README.md](dataset/README.md) says how,
  and what was not verified.

## Origin

Built as a technical exercise for an investment firm, in autumn 2026.

The original system ran end to end, on a Kestra server, the Claude API and a Salesforce organisation. Its Kestra
history holds 21,265 executions over thirteen weeks, 99.2% of them successful. In the first week, 235 executions
ran the processing flow on a call recording or a mail (216 succeeded) and 69 prepared a meeting brief (66
succeeded); proposals were approved and rejected in Salesforce. The scheduled flows then kept running: mail
polling, application of approved proposals, weekly rules. That history and its data belonged to the exercise and
are not published; these counts are the only figures quoted from it, and no quality measurement is.

This repository is a rewrite of that system on an invented dataset. The engine is the same design, renamed in
English, cut into smaller functions and covered by the tests above. What has not been done again on the new data is
said where it applies: the agents have not been run on it (`make demo-live`), and the integrations have not been
deployed from it.

I built the project with coding agents working under my direction, and reworked it for publication in December 2026
in the same way.

Released under the [MIT licence](LICENSE).
