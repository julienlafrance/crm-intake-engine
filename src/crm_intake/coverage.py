"""Who has not been contacted for too long? A rule without a model.

Each contact has a rank, each rank a number of days. A contact beyond it gets a reminder task, unless something
is already planned with them or a reminder is still open: running the rule twice creates nothing twice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .crm import Crm

THRESHOLDS = {"A": 30, "B": 90, "C": 180}  # days without contact, by rank
REMINDER = "reminder"

DUE, PLANNED, REMINDED = "reminder_due", "already_planned", "reminder_open"


@dataclass(frozen=True)
class Overdue:
    contact: dict
    days: int
    state: str
    activity: str | None = None  # what is planned, when the state is PLANNED


@dataclass
class CoverageReport:
    overdue: list[Overdue] = field(default_factory=list)
    created: list[str] = field(default_factory=list)  # ids of the reminder tasks

    def names(self, state: str) -> list[str]:
        return [o.contact["name"] for o in self.overdue if o.state == state]


def overdue_contacts(
    contacts: list[dict], tasks: list[dict], events: list[dict], thresholds: dict[str, int], today: date
) -> list[Overdue]:
    """Contacts strictly beyond their threshold, the longest silence first.

    Planned means an open task or an event dated today or later. An undated or closed task is not a plan, and
    neither is our own reminder. A contact without a rank or a last contact is left out.
    """
    found = []
    for contact in contacts:
        threshold, last = thresholds.get(contact.get("rank")), contact.get("last_contact")
        if threshold is None or last is None:
            continue
        days = (today - date.fromisoformat(last)).days
        if days <= threshold:
            continue
        open_tasks = [t for t in tasks if t["contact_id"] == contact["id"] and not t["closed"]]
        planned = [(t["due_date"], t["subject"]) for t in open_tasks if t["kind"] != REMINDER and t["due_date"]]
        planned += [(e["date"][:10], e["subject"]) for e in events if e["contact_id"] == contact["id"] and e["date"]]
        planned = sorted(p for p in planned if p[0] >= today.isoformat())
        if planned:
            found.append(Overdue(contact, days, PLANNED, f"{planned[0][1]} ({planned[0][0]})"))
        elif any(t["kind"] == REMINDER for t in open_tasks):
            found.append(Overdue(contact, days, REMINDED))
        else:
            found.append(Overdue(contact, days, DUE))
    return sorted(found, key=lambda o: (-o.days, o.contact["name"]))


def run_coverage(
    crm: Crm, today: date, thresholds: dict[str, int] = THRESHOLDS, dry_run: bool = False
) -> CoverageReport:
    """Apply the rule: create the reminders due, and write its state on each contact."""
    contacts = crm.find("contact")
    tasks, events = crm.find("task", closed=False), crm.find("event")
    report = CoverageReport(overdue_contacts(contacts, tasks, events, thresholds, today))
    if dry_run:
        return report
    members = {m["id"]: m["name"] for m in crm.find("member")}
    for item in report.overdue:
        contact = item.contact
        if item.state == DUE:
            task = {
                "subject": f"Contact {contact['name']} (rank {contact['rank']}, {item.days} days without contact)",
                "kind": REMINDER,
                "due_date": today.isoformat(),
                "closed": False,
                "contact_id": contact["id"],
                "account_id": contact["account_id"],
                "responsible": members.get(contact["owner_id"]),
            }
            report.created.append(crm.create("task", task))
        crm.update("contact", contact["id"], {"coverage": item.state, "coverage_date": today.isoformat()})
    late = {o.contact["id"] for o in report.overdue}
    for contact in contacts:
        if contact["coverage"] and contact["id"] not in late:
            crm.update("contact", contact["id"], {"coverage": None, "coverage_date": None})
    return report
