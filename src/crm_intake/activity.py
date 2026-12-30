"""The completed task that records a mail on its sender."""

from __future__ import annotations

from .crm import Crm


def log_mail(crm: Crm, contact_id: str, account_id: str | None, mail: dict, note_id: str | None) -> bool:
    """One task per mail, already closed, so that it never counts as planned activity. False when it exists."""
    subject = f"Mail: {mail['subject']}"[:255]
    if crm.find("task", contact_id=contact_id, kind="mail", due_date=mail["date"], subject=subject):
        return False
    crm.create(
        "task",
        {
            "subject": subject,
            "kind": "mail",
            "due_date": mail["date"],
            "closed": True,
            "contact_id": contact_id,
            "account_id": account_id,
            "note_id": note_id,
        },
    )
    return True
