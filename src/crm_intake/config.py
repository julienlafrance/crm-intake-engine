"""Who we are, for the engine: the organisation's names and mail domain, and its time zone.

The organisation and its staff are never entities of a source. The defaults describe the invented fund of
`dataset/`; the environment overrides them.
"""

from __future__ import annotations

import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

TIMEZONE = ZoneInfo(os.environ.get("CRM_INTAKE_TIMEZONE", "Europe/Paris"))


def _values(variable: str, default: str) -> frozenset[str]:
    raw = os.environ.get(variable, default)
    return frozenset(value.strip().lower() for value in raw.split(",") if value.strip())


ORGANISATION_NAMES = _values("CRM_INTAKE_ORG_NAMES", "alder quay,alder quay partners")
STAFF_DOMAINS = _values("CRM_INTAKE_STAFF_DOMAINS", "alderquay.example")
INTAKE_MAILBOX = os.environ.get("CRM_INTAKE_MAILBOX", "intake@alderquay.example").lower()


def is_staff_address(address: str | None) -> bool:
    return (address or "").lower().rsplit("@", 1)[-1] in STAFF_DOMAINS


def today() -> date:
    """Today in the organisation's time zone, whatever the clock of the server."""
    return datetime.now(TIMEZONE).date()
