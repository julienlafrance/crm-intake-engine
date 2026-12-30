# Evaluation

## What is measured

The deterministic half: the engine's decisions, given an extraction. The demo compares its output with a recorded
one, and the tests check values, failures and simultaneous duplicates. `make mutants` removes 23 rules one at a time
and requires the tests to fail each time.

These checks show that the engine does what was decided. They do not show that the decisions suit a real team.

## What is not

Whether the agents extract the right things, at what cost and how fast. No figure is given because none was measured
on this dataset.

## Measuring the agents

```bash
export ANTHROPIC_API_KEY=...
make demo-live
```

Each source is read by its agent, on the CRM in memory. The raw answer is saved under `demo/live/<date>/` with the
model, the reads, the number of turns and the token usage. The outcome is then compared with that of the hand-written
extraction: links, proposals and fact keys, not wording. The command prints what is missing and what is extra.

Three sources are a smoke test, not a benchmark: one run says nothing about a success rate. The hand-written
extractions are one person's reading, and an agent can differ from them and be right. The call is also not a fair
target as it stands: its extraction holds a deliberate false quote.

The default model is `claude-sonnet-5-5`, which the first version used; `CRM_INTAKE_MODEL` changes it. The prompts were
rewritten in English and shortened for this repository, and have not been run since.
