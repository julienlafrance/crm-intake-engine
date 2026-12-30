"""A mail, in the shape Microsoft Graph gives a message.

An external sender is a person the CRM may not know: the address comes from the mail itself, never from the
model's reading. A colleague who forwards something is a source, never a contact, and their address is not given
to the model. Automatic mails and newsletters are dropped before any model reads them.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from hashlib import sha256

from ..config import INTAKE_MAILBOX, TIMEZONE, is_staff_address
from ..text import content_hash, plain
from .model import Source

SENDER_MENTION = "[sender's address]"
# A service, not a person: its mail is read, but it is never proposed as a contact.
ROLE_WORDS = frozenset(
    "accueil admin administration bonjour bureau communication compliance comptabilite conformite contact contacts "
    "direction equipe evenement evenements events facturation hello info information infos marketing nepasrepondre "
    "newsletter no-reply noreply notification notifications office recrutement rh secretariat service support "
    "team".split()
)


def from_mail(message: dict) -> Source:
    name, address = _sender(message)
    subject = (message.get("subject") or "").strip() or "(no subject)"
    received = datetime.fromisoformat(message["receivedDateTime"].replace("Z", "+00:00")).astimezone(TIMEZONE)
    staff = is_staff_address(address)
    not_a_contact = staff or _is_service(name, address)
    body = _new_text(message)
    if staff:
        body = re.sub(re.escape(address), SENDER_MENTION, body, flags=re.I)
        who = f"{name or 'colleague'} (internal)"
    else:
        who = f"{name} <{address}>" if name else f"<{address}>"
    note = f"<p><b>Mail from {html.escape(who)}</b>, {received:%Y-%m-%d %H:%M}</p>" + "".join(
        f"<p>{html.escape(line)}</p>" for line in body.splitlines() if line.strip()
    )
    return Source(
        identity=identity(message),
        origin="mail",
        title=f'Mail "{subject[:80]}"',
        anchor=received.date(),
        author="",
        text="\n".join([f"Mail: {subject}", f"Date: {received:%Y-%m-%d}", f"From: {who}", "", body]),
        content_hash=content_hash(f"{subject}\n{body}"),
        body_html=note,
        url=message.get("webLink"),
        sender=None if not_a_contact or not address else {"name": name, "email": address, "subject": subject},
        excluded_names=[name] if not_a_contact and name else [],
        excluded_emails=[address] if not_a_contact and address else [],
        from_staff=staff,
    )


def identity(message: dict) -> str:
    """Hash of the Message-ID: it survives a move to another folder and has a fixed length."""
    return "mail:" + sha256((message.get("internetMessageId") or message["id"]).encode()).hexdigest()[:40]


def ignored_reason(message: dict, mailbox: str = INTAKE_MAILBOX) -> str | None:
    """Why a mail is dropped before the model, or None when it is a source."""
    headers = {h.get("name", "").lower(): h.get("value", "") for h in message.get("internetMessageHeaders") or []}
    if message.get("isDraft"):
        return "draft"
    if headers.get("auto-submitted", "no").lower() not in ("", "no"):
        return "automatic mail"
    bulk = headers.get("precedence", "").lower() in ("bulk", "list", "junk")
    if bulk or "list-unsubscribe" in headers or "list-id" in headers:
        return "newsletter or mailing list"
    if _sender(message)[1] == mailbox:
        return "sent by the intake mailbox itself"
    return None


def _sender(message: dict) -> tuple[str, str]:
    address = (message.get("from") or {}).get("emailAddress") or {}
    return (address.get("name") or "").strip(), (address.get("address") or "").strip().lower()


def _new_text(message: dict) -> str:
    """The text the sender just wrote (uniqueBody, without the quoted history), else the whole body."""
    for part in (message.get("uniqueBody") or {}, message.get("body") or {}):
        content = (part.get("content") or "").strip()
        if content:
            if part.get("contentType", "text").lower() == "html":
                content = re.sub(r"<[^>]+>", " ", html.unescape(content))
            return re.sub(r"\n{3,}", "\n\n", content.replace("\r\n", "\n")).strip()
    return ""


def _is_service(name: str, address: str) -> bool:
    mailbox = plain(address.split("@", 1)[0])
    words = set(plain(name).replace("-", " ").split()) | set(re.split(r"[._+\-]", mailbox)) | {mailbox}
    return bool(words & ROLE_WORDS)
