"""The offline demonstration: `make demo`. No account, no key, no network.

Three sources go through the engine on a CRM in memory, with extractions written by hand. Two proposals are
approved, one is rejected, and one source is replayed. The output is compared with `expected.txt`.
"""

from __future__ import annotations

import difflib
import sys
from pathlib import Path

import dataset
from crm_intake.apply import apply
from crm_intake.crm import MemoryCrm
from crm_intake.crm.base import TABLES
from crm_intake.intake import Result, process_source
from crm_intake.report import report

EXPECTED = Path(__file__).with_name("expected.txt")
NOTICE = """\
Hand-written extractions: this demo exercises the deterministic half.
The agents are not run, and nothing here measures them. `make demo-live` runs them."""
WATCHED = {
    "account": ("stage", "revenue", "dormant_date"),
    "contact": ("last_contact", "title", "email"),
    "fact": ("type", "text"),
    "proposal": ("kind", "status"),
}


def main(argv: list[str]) -> int:
    lines = demonstrate()
    print("\n".join(lines))
    if "--update" in argv:
        EXPECTED.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return 0
    difference = list(
        difflib.unified_diff(
            EXPECTED.read_text(encoding="utf-8").splitlines(), lines, "expected", "obtained", lineterm=""
        )
    )
    if difference:
        print("\nFAILED: the output differs from demo/expected.txt\n" + "\n".join(difference), file=sys.stderr)
        return 1
    print("\nOK: the output is the one recorded in demo/expected.txt")
    return 0


def demonstrate() -> list[str]:
    crm = MemoryCrm()
    dataset.load(crm)
    lines = [*NOTICE.splitlines(), "", f"CRM loaded: {_counts(crm)}"]

    before = _state(crm)
    for number, name in enumerate(("call", "note", "mail"), start=1):
        lines += _title(f"{number}. {dataset.source(name).label}")
        lines += report(_process(crm, name))
    lines += _title("What the three sources wrote")
    lines += _changes(before, _state(crm))

    before = _state(crm)
    lines += _title("4. A person decides")
    lines += _decide(crm, "approved", kind="link_note", account="Oskervan")
    lines += _decide(crm, "approved", kind="create_contact", account="Orvanche Textile")
    lines += _decide(crm, "rejected", kind="link_note", account="Pellovar Cosmétiques")
    lines += _title("What the two approvals wrote")
    lines += _changes(before, _state(crm))

    lines += _title("5. The call is delivered again")
    counts = _counts(crm)
    lines += report(_process(crm, "call"))
    lines.append(f"CRM before: {counts}")
    lines.append(f"CRM after:  {_counts(crm)}")
    return lines


def _process(crm: MemoryCrm, name: str) -> Result:
    return process_source(crm, dataset.source(name), lambda *_: dataset.extraction(name), dataset.look_up)


def _decide(crm: MemoryCrm, status: str, kind: str, account: str) -> list[str]:
    account_id = crm.find("account", name=account)[0]["id"]
    (proposal,) = crm.find("proposal", kind=kind, account_id=account_id, status="pending")
    crm.update("proposal", proposal["id"], {"status": status})
    lines = [f"{proposal['name']} {status}: {proposal['text']}"]
    if status == "approved":
        lines.append(f"  -> {apply(crm, proposal['id']).message}")
    return lines


def _state(crm: MemoryCrm) -> dict[tuple[str, str], dict]:
    return {
        (table, row["id"]): {"name": row.get("name"), **{field: row[field] for field in fields}}
        for table, fields in WATCHED.items()
        for row in crm.find(table)
    }


def _changes(before: dict, after: dict) -> list[str]:
    lines = []
    for key, row in after.items():
        table, name = key[0], row["name"] or ""
        shown = {f: v for f, v in row.items() if f != "name" and v is not None}
        if key not in before:
            lines.append(f"  + {table} {name}".rstrip() + ": " + ", ".join(f"{f}={v}" for f, v in shown.items()))
        elif before[key] != row:
            changed = [f"{f} {before[key][f]} -> {v}" for f, v in row.items() if v != before[key][f]]
            lines.append(f"  ~ {table} {name}: " + ", ".join(changed))
    return lines or ["  no change"]


def _counts(crm: MemoryCrm) -> str:
    return ", ".join(f"{table} {len(crm.find(table))}" for table in TABLES)


def _title(text: str) -> list[str]:
    return ["", text, "-" * len(text)]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
