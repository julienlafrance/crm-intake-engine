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

1. `extraction.py` drops what quotes nothing, and what a mail may not decide.
2. `companies.py` prepares the creations: a company found once in the registry, or the company of a mail's sender.
3. `entities.py` links proven names, asks about uncertain ones, proposes unknown ones.
4. `facts.py` confirms, records, or proposes an update when a fact contradicts a field.
5. `stages.py` proposes stage changes, unless the source is older than the last one.
6. `commitments.py` turns promises into dated tasks.

`names.py` is the only module that turns a name into a certain record; `questions.py` holds what waits for an answer.

## The CRM

`crm/base.py` defines the interface: find by equality, get, create, update, upsert. It also lists every table and
field. The engine never writes a query, so a second implementation is small. `crm/memory.py` serves the demo and the
tests; `crm/salesforce.py` maps the same fields to the REST API.

## Failure

- The model or the network fails during an intake: the lock is released and the error is raised. Running the source
  again completes it, and the unique keys prevent duplicates.
- The process dies: its lock expires after fifteen minutes.
- An application fails halfway: the proposal gets the status "error", with the steps already written. Approving it
  again completes it.

Two known gaps. The lock on a **new version** of a known source is a read followed by a write, not a unique key: two
different new versions arriving together can both be processed. And the writes of one plan are separate calls, with no
transaction around them.
