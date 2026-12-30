"""The data of a decision: the CRM as read, the proposals, the plan."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from ..crm.base import Crm
from ..resolution import Known


@dataclass
class Snapshot:
    """The CRM records a decision needs, read once."""

    accounts: list[dict]
    contacts: list[dict]
    facts: list[dict]
    members: list[dict]

    @classmethod
    def load(cls, crm: Crm) -> Snapshot:
        return cls(crm.find("account"), crm.find("contact"), crm.find("fact"), crm.find("member"))

    @cached_property
    def companies(self) -> list[Known]:
        return [Known(a["name"], tuple(a.get("aliases") or ()), a) for a in self.accounts]

    @cached_property
    def accounts_by_id(self) -> dict[str, dict]:
        return {a["id"]: a for a in self.accounts}

    def account_of(self, contact: dict) -> dict | None:
        return self.accounts_by_id.get(contact.get("account_id"))

    def member_name(self, member_id: str | None) -> str | None:
        return next((m["name"] for m in self.members if m["id"] == member_id), None)


@dataclass
class Proposal:
    """A change that waits for a person."""

    kind: str  # link_note | create_account | create_contact | create_task | change_stage | update_field
    key: str
    text: str
    values: dict  # what apply() writes once approved
    quote: str
    target: str = ""
    account_id: str | None = None
    contact_id: str | None = None
    owner_id: str | None = None
    level: str | None = None  # verified | uncertain | new; None when no record had to be recognised
    justification: str = ""
    failed_checks: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Ignored:
    kind: str  # entity | person | fact | stage | commitment
    what: str
    why: str
    quote: str = ""

    def __str__(self) -> str:
        return f'{self.kind} "{self.what}": {self.why}'


@dataclass
class Plan:
    """Everything one source leads to. `plan()` fills it, `execute()` writes it."""

    # Written without asking: internal, and easy to correct by hand.
    link_accounts: dict[str, str] = field(default_factory=dict)  # name -> id
    link_contacts: dict[str, str] = field(default_factory=dict)
    last_contact: list[dict] = field(default_factory=list)  # {"id", "name", "old", "new"}
    facts_create: list[dict] = field(default_factory=list)
    facts_confirm: list[dict] = field(default_factory=list)  # {"id", "label", "key"} and the evidence
    facts_known: list[dict] = field(default_factory=list)  # {"label", "quote"}: already a field of the account
    mail_tasks: list[dict] = field(default_factory=list)
    # Left to a person.
    proposals: list[Proposal] = field(default_factory=list)
    # Left out, with the reason.
    ignored: list[Ignored] = field(default_factory=list)
    rejected: list[dict] = field(default_factory=list)  # quotes that are not in the source
    instructions: list[str] = field(default_factory=list)  # planted in a mail for the tool
    registry: list[str] = field(default_factory=list)  # what the company registry answered

    @property
    def empty(self) -> bool:
        """Nothing in the source concerns the CRM: not even a note is written."""
        return not (
            self.link_accounts
            or self.link_contacts
            or self.last_contact
            or self.facts_create
            or self.facts_confirm
            or self.proposals
        )

    @property
    def fact_keys(self) -> list[str]:
        return [f["key"] for f in [*self.facts_create, *self.facts_confirm] if f.get("key")]

    def ignore(self, kind: str, what: str, why: str, quote: str = "") -> None:
        self.ignored.append(Ignored(kind, what, why, quote))


@dataclass
class Found:
    """The records behind a name, and whether the name proves them."""

    status: str
    records: list[dict] = field(default_factory=list)
    matches: tuple[Any, ...] = ()
    reason: str = ""  # why a single record is not proven

    @property
    def record(self) -> dict:
        return self.records[0]
