"""What the steps of a decision share."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..keys import proposal_key
from ..registry import Lookup
from ..sources import Source
from ..text import plain
from .companies import NewCompanies
from .model import Plan, Proposal, Snapshot
from .names import Names
from .questions import Questions


@dataclass
class Context:
    source: Source
    extraction: dict
    crm: Snapshot
    plan: Plan
    names: Names
    questions: Questions
    new_companies: NewCompanies
    registry: dict[str, Lookup]
    suggestions: dict[str, dict]
    not_created_yet: set[str] = field(default_factory=set)  # names that depend on a pending creation

    def key(self, kind: str, target: str) -> str:
        return proposal_key(self.source.identity, kind, target)

    def propose(self, proposal: Proposal) -> None:
        self.plan.proposals.append(proposal)

    def proposed(self, key: str) -> bool:
        return any(p.key == key for p in self.plan.proposals)

    def wait_for_creation(self, name: str) -> None:
        self.not_created_yet.add(plain(name))

    def not_certain(self, mention: str) -> str:
        """Why a statement is dropped when its subject is not proven and no question can carry it."""
        if plain(mention) in self.names.unsaid:
            return f'"{mention}" is the name of a record but is not in the source, and no question can carry it'
        return f'"{mention}" is not recognised with certainty'
