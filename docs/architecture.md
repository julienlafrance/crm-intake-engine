# Architecture

The README shows the path of a source. This page says what each step is responsible for.

| Step | Module | Reads | Writes |
|---|---|---|---|
| Source | `sources/` | the payload | nothing: identity, version, people met, text for the model |
| Lock | `intake.py` | the source's key | the lock, on a unique key |
| Extraction | `agents/` | a snapshot of the CRM | nothing |
| Registry | `registry.py` | the French company registry, for unknown names only | nothing |
| Decision | `planning/` | the extraction, the snapshot, the registry's answers | nothing |
| Writing | `execute.py` | the plan | note, links, facts, last contacts, proposals |
| Application | `apply.py`, `replay.py` | one approved proposal, the CRM as it is now | the change |

## The decision

`plan()` runs six steps on one shared context, each in its own module:

1. `extraction.py` drops what quotes nothing, then `decide.py` drops what a mail may not decide.
2. `companies.py` prepares the creations: a company found once in the registry, or the company of a mail's sender.
3. `entities.py` links proven names, asks about uncertain ones, proposes unknown ones.
4. `facts.py` confirms, records, or proposes an update when a fact contradicts a field.
5. `stages.py` proposes stage changes, unless the source is older than the last one.
6. `commitments.py` turns promises into dated tasks.

`names.py` decides what a name proves. The two proofs that are not names are compared where they are read: a registry
number in `companies.py`, a sender's address and mail domain in `entities.py`. `questions.py` holds what waits for an
answer.

An instruction planted in a mail is caught in two ways. If the agent reports it, nothing drawn from it is kept. If the
agent obeys in silence, what holds is the engine's own rules: a mail from outside suggests no stage, and a stage is
always proposed, never written.

## The CRM

`crm/base.py` defines the interface: find by equality, get, create, update, upsert. It also lists every table and
field. The engine never writes a query, so a second implementation is small. `crm/memory.py` serves the demo and the
tests; `crm/salesforce.py` maps the same fields to the REST API.

## The coverage rule

`coverage.py` is apart from the path of a source. `crm-intake coverage` lists the contacts silent for longer than their
rank allows and creates one reminder task for each, unless something is already planned. It calls no model.

## Failure

- The model, the network or the CRM fails during an intake: the lock is released and the error is raised. Running the
  source again completes it. The note is found through the source, which keeps its id as soon as it exists.
- The process dies: its lock expires after fifteen minutes.
- An application fails halfway: the proposal gets the status "error", with the steps already written. Approving it
  again completes it.
- The stage or the figure has changed since the proposal: the proposal gets the status "error" and nothing is written.

Known gaps:

- Only the **first** delivery of a source is locked by a unique key. For a source already known, taking the lock is a
  read followed by a write: two simultaneous deliveries of a new version, or two retries after a failure, can both run.
- If the process dies between the creation of a note and the next write, which records its id, that note is orphaned.
- The writes of one plan are separate calls, with no transaction around them.
- An approval compares, then writes: a change made between the two is overwritten.
