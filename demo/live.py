"""The same three sources, read by the real agents: `make demo-live`. Needs an Anthropic API key and costs money.

The CRM stays in memory and the registry stays invented. Each raw answer is saved, dated, under `demo/live/`,
with the model, the reads and the token usage, then compared with the hand-written extraction.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import dataset
from crm_intake.agents import AgentError, AgentExtractor
from crm_intake.crm import MemoryCrm
from crm_intake.intake import process_source
from crm_intake.planning import Plan
from crm_intake.report import report

OUTPUT = Path(__file__).with_name("live")


def main(client: Any = None, output: Path = OUTPUT) -> int:
    folder = output / datetime.now(UTC).strftime("%Y-%m-%dT%H%M%SZ")
    folder.mkdir(parents=True)
    failures = 0
    for name in ("call", "note", "mail"):
        extractor = AgentExtractor(client)
        print(f"\n{name}: {dataset.source(name).label}")
        try:
            plan = _run(name, extractor)
        except AgentError as error:
            print(f"  the agent failed: {error}")
            failures += 1
            continue
        _save(folder / f"{name}.json", extractor)
        expected = _run(name, lambda *_, n=name: dataset.extraction(n))
        print("\n".join(_compare(_summary(plan), _summary(expected))))
    print(f"\nRaw answers: {folder}")
    return 1 if failures else 0


def _run(name: str, extract) -> Plan:
    crm = MemoryCrm()
    dataset.load(crm)
    result = process_source(crm, dataset.source(name), extract, dataset.look_up)
    if isinstance(extract, AgentExtractor):
        print("\n".join(report(result)))
    return result.plan


def _save(path: Path, extractor: AgentExtractor) -> None:
    run = extractor.last_run
    saved = {
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": run.model,
        "turns": run.turns,
        "attempts": run.attempts,
        "usage": dict(run.usage),
        "reads": [asdict(read) for read in run.reads],
        "output": run.output,
    }
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _summary(plan: Plan) -> set[str]:
    """What the source changes in the CRM, without wording: comparable between two extractions."""
    proposed = {f"{p.kind} on {p.target}" for p in plan.proposals}
    linked = {f"link to {name}" for name in [*plan.link_accounts, *plan.link_contacts]}
    return proposed | linked | {f"fact {key}" for key in plan.fact_keys}


def _compare(obtained: set[str], expected: set[str]) -> list[str]:
    lines = [f"Compared with the hand-written extraction: {len(obtained & expected)} of {len(expected)} found"]
    lines += [f"  missing: {item}" for item in sorted(expected - obtained)]
    return lines + [f"  extra: {item}" for item in sorted(obtained - expected)]


if __name__ == "__main__":
    sys.exit(main())
