"""The extractor used by the intake: one agent per kind of source, and the level of each match it claims."""

from __future__ import annotations

import re
from importlib.resources import files
from typing import Any

from ..crm import Crm
from ..extraction import contract, contract_errors
from ..intake import Extraction, is_proven
from ..planning import Snapshot
from ..sources import Source
from ..text import plain
from .runner import AgentRun, run_agent
from .tools import Read, ReadTools, crm_lists

# Words that show nothing was read ("the record confirms the stage").
_EMPTY_WORDS = frozenset(
    "record records facts known fact source company contact person name names same close only read reading agrees "
    "agree confirms confirmed matches match mentions mentioned with this that from which stage sector process "
    "transcript heard written call note mail plausible seems".split()
)


class AgentExtractor:
    """Callable by `process_source`. Keeps its last run, for whoever records or measures it."""

    def __init__(self, client: Any = None, model: str | None = None):
        self.client, self.model = client, model
        self.last_run: AgentRun | None = None

    def __call__(self, source: Source, crm: Crm, snapshot: Snapshot) -> Extraction:
        accounts = {a["name"] for a in snapshot.accounts}
        contacts = {c["name"] for c in snapshot.contacts}
        lists = crm_lists(snapshot)
        self.last_run = run_agent(
            system=_prompt("common") + "\n" + _prompt(source.origin),
            crm_lists=f"Companies of the CRM:\n{lists['companies']}\n\nPeople of the CRM:\n{lists['people']}",
            source=f"Source of {source.anchor.isoformat()}:\n\n{source.text}",
            tools=ReadTools(snapshot),
            schema=contract(source.origin),
            check=lambda answer: contract_errors(answer, accounts, contacts),
            client=self.client,
            model=self.model,
        )
        content = self.last_run.output
        reads = self.last_run.reads
        levels = {e["name"]: verified_level(e, reads, is_proven(e, snapshot)) for e in content["entities"]}
        return Extraction(content, levels)


def _prompt(name: str) -> str:
    return (files("crm_intake") / "prompts" / f"{name}.md").read_text(encoding="utf-8")


def verified_level(entity: dict, reads: list[Read], proven: bool) -> tuple[str, list[str]]:
    """The level shown to a person, and the checks that failed.

    "verified" is earned: the agent read the record during this run, and its justification cites something that
    is its own: its sector, its description or a known fact.
    """
    record = entity.get("crm_record")
    if not record:
        return ("new" if entity["level"] == "new" else "uncertain"), []
    if proven:
        return "verified", []
    failed = []
    on_record = [r for r in reads if r.record == record]
    if not on_record:
        failed.append("record not read during this run")
    read_words = set().union(*(_words(r.evidence) for r in on_record))
    cited = _words(entity.get("justification")) - _words(record) - _words(entity["name"])
    if not cited & read_words:
        failed.append("the justification cites nothing that was read")
    if entity["level"] != "verified":
        failed.append("judged uncertain by the agent")
    return ("uncertain" if failed else "verified"), failed


def _words(text: str | None) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", plain(text)) if len(w) >= 4 and w not in _EMPTY_WORDS}
