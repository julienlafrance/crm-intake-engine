"""Labels and small phrases shown to the person who validates."""

from __future__ import annotations

from ..text import plain
from .model import Snapshot

STAGE_LABELS = {
    "lead": "lead",
    "qualified": "qualified",
    "review": "review",
    "final_review": "final review",
    "won": "won",
    "lost": "lost",
    "dormant": "dormant",
}
ACTION_LABELS = {"follow_up": "Follow up", "first_contact": "Contact", "review": "Review"}
SUBTYPE_LABELS = {
    "financial_adviser": "financial adviser",
    "investment_bank": "investment bank",
    "law_firm": "law firm",
    "lender": "lender",
    "investor": "investor",
    "other": "other",
}


def stage_label(stage: str | None) -> str:
    return STAGE_LABELS.get(stage, stage or "none")


def euros(value: float) -> str:
    return f"EUR {float(value):,.0f}"


def topic_in_subject(topic: str, crm: Snapshot) -> str:
    """The topic of a commitment inside a task subject: no capital to begin, no full stop at the end.

    A name of the CRM or an acronym keeps its capital.
    """
    text = topic.strip().rstrip(" .").strip()
    first = text.split(" ", 1)[0].strip(",;:") if text else ""
    names = {
        plain(name.split()[0]) for a in crm.accounts for name in (a["name"], *(a["aliases"] or ())) if name.strip()
    }
    names |= {plain(c.get(f)) for c in crm.contacts for f in ("first_name", "last_name")}
    ordinary_word = first[:1].isupper() and first[1:] == first[1:].lower() and plain(first) not in names
    return text[0].lower() + text[1:] if ordinary_word else text
