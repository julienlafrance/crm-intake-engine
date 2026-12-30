# The invented fund

Alder Quay Partners, its team, the 22 companies and 14 contacts of its CRM, and the three sources were written for
this repository. No record, note, mail or recording of a real person or company was used, or adapted.

| File | Content |
|---|---|
| `accounts.json`, `contacts.json`, `members.json`, `facts.json`, `tasks.json`, `events.json` | the CRM before the sources |
| `sources/` | a call transcript, a typed note, a mail with a planted instruction, all in French |
| `extractions/` | what an agent should return for each source, **written by hand** |
| `registry.json` | the answer of the company registry, written by hand |

`load()` puts the records in any CRM, with the keys computed by the engine.

The transcript was typed, not recorded, and its mistakes were chosen: "Oscar Vane" for Oskervan is too far for the
engine to find alone, and "Pellovar" is part of a name that belongs to another company. The extraction of the call
holds one deliberate error, a figure with a quote that nobody said, to show that it is rejected.

Checked by `tests/test_dataset.py`: phone numbers start with one of the six roots that the French national numbering
plan (Arcep) reserves for works of fiction: 01 99 00, 02 61 91, 03 53 01, 04 65 71, 05 36 49 and 06 39 98. Domains end
in `.example`, and the registry number fails the checksum that real ones pass.

Not checked: whether a real company or person bears one of these names, which were chosen to be unlikely.
