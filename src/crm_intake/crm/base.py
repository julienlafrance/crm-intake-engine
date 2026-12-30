"""What the engine asks of a CRM: read by equality, write by id, refuse duplicates.

The engine never sees a query language. Filters are equalities; anything else is decided in Python, where it is
tested. `TABLES` is the whole data model: a field that is not listed here is an error in both implementations.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


class CrmError(Exception):
    """The CRM refused a call, or a write would contradict what it holds."""


class DuplicateError(CrmError):
    """A unique field already holds this value: someone else wrote the record first."""


@dataclass(frozen=True)
class Table:
    fields: tuple[str, ...]
    unique: tuple[str, ...] = ()
    computed: tuple[str, ...] = ()  # filled by the CRM, never written by the engine


STAGE_DATES = {
    "lead": "lead_date",
    "qualified": "qualified_date",
    "review": "review_date",
    "final_review": "final_review_date",
    "lost": "lost_date",
    "dormant": "dormant_date",
}

TABLES: dict[str, Table] = {
    "account": Table(
        (
            *("name", "key", "aliases", "kind", "subtype", "sector", "description", "city", "postal_code"),
            *("registry_number", "mail_host", "stage", *STAGE_DATES.values()),
            *("revenue", "ebitda", "capex", "process", "owner_id"),
        ),
        unique=("key", "registry_number"),
    ),
    "contact": Table(
        (
            *("first_name", "last_name", "key", "title", "email", "phone", "account_id", "owner_id"),
            *("rank", "last_contact", "coverage", "coverage_date"),
        ),
        unique=("key",),
        computed=("name",),
    ),
    "member": Table(("name", "email")),
    "note": Table(("title", "body")),
    "note_link": Table(("note_id", "record_id")),
    "fact": Table(
        (
            *("account_id", "contact_id", "type", "text", "classification", "date", "last_confirmed"),
            *("period", "unit", "quote", "source_url", "spoken_at"),
            *("key", "note_id"),
        ),
        unique=("key",),
    ),
    "task": Table(
        (
            *("subject", "kind", "due_date", "closed", "contact_id", "account_id", "responsible"),
            *("description", "note_id", "source_url", "spoken_at"),
        )
    ),
    "event": Table(("subject", "date", "contact_id", "account_id")),
    "proposal": Table(
        (
            *("kind", "status", "key", "text", "quote", "level", "checks", "plan", "result"),
            *("source_key", "source_label", "source_url", "spoken_at", "note_id"),
            *("account_id", "contact_id", "owner_id"),
        ),
        unique=("key",),
        computed=("name",),
    ),
    "source": Table(
        ("key", "origin", "anchor", "content_hash", "version", "note_id", "extraction"),
        unique=("key",),
        computed=("modified_at",),
    ),
}


class Crm(Protocol):
    def find(self, table: str, **equals: Any) -> list[dict]:
        """The records whose fields equal the given values (None: empty field), with every field of the table."""

    def get(self, table: str, record_id: str) -> dict:
        """One record; CrmError when it does not exist."""

    def create(self, table: str, fields: dict) -> str:
        """The new record's id; DuplicateError when a unique field is taken."""

    def update(self, table: str, record_id: str, fields: dict) -> None: ...

    def upsert(self, table: str, unique_field: str, value: str, fields: dict) -> tuple[str, bool]:
        """Create the record or update the one that holds `value`: (id, created)."""


def full_name(record: dict) -> str:
    return " ".join(part for part in (record.get("first_name"), record.get("last_name")) if part)
