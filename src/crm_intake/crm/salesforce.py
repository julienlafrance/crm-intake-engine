"""The CRM interface on the Salesforce REST API (client-credentials flow).

`MAPPING` is the only place that knows Salesforce names. The custom fields are those of
`integrations/salesforce/`. Unique fields are external ids, so Salesforce itself refuses a duplicate.
"""

from __future__ import annotations

import base64
import html
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import requests

from .base import TABLES, CrmError, DuplicateError

API_VERSION = "v67.0"
TIMEOUT = 60


def _same(value: Any) -> Any:
    return value


@dataclass(frozen=True)
class Field:
    api_name: str  # as read
    write_name: str | None = None  # when a different field must be written
    encode: Callable[[Any], Any] = _same
    decode: Callable[[Any], Any] = _same
    literal: Callable[[Any], str] | None = None  # in a filter, when it is not a quoted text
    readable: bool = True


def _split(value: str | None) -> list[str]:
    return [part.strip() for part in (value or "").split(";") if part.strip()]


def _custom(*names: str) -> dict[str, Field]:
    """stage -> Stage__c."""
    return {name: Field(f"{name[0].upper()}{name[1:]}__c") for name in names}


def _standard(**names: str) -> dict[str, Field]:
    return {name: Field(api_name) for name, api_name in names.items()}


ALIASES = Field("Aliases__c", encode=lambda v: ";".join(v) if v else None, decode=_split)
CLOSED = Field("IsClosed", "Status", encode=lambda closed: "Completed" if closed else "Not Started")
DUE_DATE = Field("ActivityDate", literal=str)  # SOQL writes a date without quotes
# Written in base64, and never read back: the engine rewrites a note, it does not edit one.
NOTE_BODY = Field("Content", encode=lambda text: base64.b64encode((text or "").encode()).decode(), readable=False)
# Rich text: a mail is quoted here, possibly a hostile one. It is escaped, never interpreted.
RICH_TEXT = {
    "encode": lambda v: html.escape(v, quote=False) if v else v,
    "decode": lambda v: html.unescape(v or ""),
}

MAPPING: dict[str, tuple[str, dict[str, Field]]] = {
    "account": (
        "Account",
        _standard(name="Name", sector="Industry", description="Description", revenue="AnnualRevenue")
        | _standard(city="BillingCity", postal_code="BillingPostalCode", key="Normalized_key__c")
        | {"aliases": ALIASES}
        | _custom("kind", "subtype", "registry_number", "mail_host", "stage", "ebitda", "capex", "process")
        | _custom("lead_date", "qualified_date", "review_date", "final_review_date", "lost_date", "dormant_date")
        | {"owner_id": Field("Team_owner__c")},
    ),
    "contact": (
        "Contact",
        _standard(name="Name", first_name="FirstName", last_name="LastName", title="Title", email="Email")
        | _standard(phone="Phone", account_id="AccountId", key="Contact_key__c", owner_id="Team_owner__c")
        | _custom("rank", "last_contact", "coverage", "coverage_date"),
    ),
    "member": ("Team_member__c", _standard(name="Name") | _custom("email")),
    "note": ("ContentNote", _standard(title="Title") | {"body": NOTE_BODY}),
    "note_link": ("ContentDocumentLink", _standard(note_id="ContentDocumentId", record_id="LinkedEntityId")),
    "fact": (
        "Fact__c",
        _standard(account_id="Account__c", contact_id="Contact__c", key="Fact_key__c")
        | {"quote": Field("Quote__c", **RICH_TEXT)}
        | _custom("type", "text", "classification", "date", "last_confirmed", "note_id")
        | _custom("period", "unit", "source_url", "spoken_at"),
    ),
    "task": (
        "Task",
        _standard(subject="Subject", description="Description", contact_id="WhoId", account_id="WhatId")
        | {"due_date": DUE_DATE, "closed": CLOSED}
        | _custom("kind", "responsible", "note_id", "source_url", "spoken_at"),
    ),
    "event": (
        "Event",
        _standard(subject="Subject", date="ActivityDate", contact_id="WhoId", account_id="WhatId"),
    ),
    "proposal": (
        "Proposal__c",
        _standard(name="Name", key="Proposal_key__c", account_id="Account__c", contact_id="Contact__c")
        | {"text": Field("Text__c", **RICH_TEXT), "quote": Field("Quote__c", **RICH_TEXT)}
        | {"owner_id": Field("Team_owner__c")}
        | _custom("kind", "status", "level", "checks", "plan", "result")
        | _custom("source_key", "source_label", "source_url", "spoken_at", "note_id"),
    ),
    "source": (
        "Processed_source__c",
        _standard(key="Source_key__c", modified_at="LastModifiedDate")
        | _custom("origin", "anchor", "content_hash", "version", "note_id", "extraction"),
    ),
}
FIXED_VALUES = {"note_link": {"ShareType": "V", "Visibility": "AllUsers"}}


class SalesforceCrm:
    def __init__(self, domain: str, client_id: str, client_secret: str, session: requests.Session | None = None):
        self._session = session or requests.Session()
        response = self._session.post(
            f"{domain.rstrip('/')}/services/oauth2/token",
            timeout=TIMEOUT,
            data={"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret},
        )
        if response.status_code != 200:
            raise CrmError(f"Salesforce refused the token request ({response.status_code})")
        token = response.json()
        self._instance = token["instance_url"]
        self._data = f"{self._instance}/services/data/{API_VERSION}"
        self._session.headers["Authorization"] = f"Bearer {token['access_token']}"

    @classmethod
    def from_env(cls) -> SalesforceCrm:
        names = ("SF_DOMAIN", "SF_CLIENT_ID", "SF_CLIENT_SECRET")
        missing = [name for name in names if not os.environ.get(name)]
        if missing:
            raise CrmError(f"missing environment variable(s): {', '.join(missing)}")
        return cls(*(os.environ[name] for name in names))

    def find(self, table: str, **equals: Any) -> list[dict]:
        api_object, fields = MAPPING[table]
        columns = ", ".join(["Id", *(f.api_name for f in fields.values() if f.readable)])
        soql = f"SELECT {columns} FROM {api_object}"
        if equals:
            conditions = [_condition(self._field(table, name), value) for name, value in equals.items()]
            soql += " WHERE " + " AND ".join(conditions)
        page = self._call("GET", f"{self._data}/query", params={"q": soql}).json()
        rows = page["records"]
        while not page.get("done", True):
            page = self._call("GET", f"{self._instance}{page['nextRecordsUrl']}").json()
            rows += page["records"]
        return [_decode(table, row) for row in rows]

    def get(self, table: str, record_id: str) -> dict:
        found = self.find(table, id=record_id)
        if not found:
            raise CrmError(f"no {table} with id {record_id!r}")
        return found[0]

    def create(self, table: str, fields: dict) -> str:
        body = self._encode(table, fields) | FIXED_VALUES.get(table, {})
        return self._call("POST", self._url(table), json=body).json()["id"]

    def update(self, table: str, record_id: str, fields: dict) -> None:
        self._call("PATCH", f"{self._url(table)}/{record_id}", json=self._encode(table, fields, clear=True))

    def upsert(self, table: str, unique_field: str, value: str, fields: dict) -> tuple[str, bool]:
        if unique_field not in TABLES[table].unique:
            raise CrmError(f"{table}.{unique_field} is not a unique field")
        external_id = self._field(table, unique_field).api_name
        url = f"{self._url(table)}/{external_id}/{quote(value, safe='')}"
        response = self._call("PATCH", url, json=self._encode(table, fields))
        if response.status_code == 201:
            return response.json()["id"], True
        return self.find(table, **{unique_field: value})[0]["id"], False  # an update answers without the id

    def _url(self, table: str) -> str:
        return f"{self._data}/sobjects/{MAPPING[table][0]}"

    def _field(self, table: str, name: str) -> Field:
        if name == "id":
            return Field("Id")
        try:
            return MAPPING[table][1][name]
        except KeyError:
            raise CrmError(f"{table}: unknown field {name}") from None

    def _encode(self, table: str, values: dict, clear: bool = False) -> dict:
        """clear: an empty value empties the field; on a creation it is left out."""
        read_only = sorted(set(values) & {"id", *TABLES[table].computed})
        if read_only:
            raise CrmError(f"{table}: field(s) unknown or read-only: {', '.join(read_only)}")
        body = {}
        for name, value in values.items():
            field = self._field(table, name)
            if value is not None or clear:
                body[field.write_name or field.api_name] = field.encode(value)
        return body

    def _call(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        try:
            response = self._session.request(method, url, timeout=TIMEOUT, **kwargs)
        except requests.RequestException as error:
            raise CrmError(f"Salesforce unreachable: {type(error).__name__}") from error
        if response.status_code < 400:
            return response
        code, message = _error_of(response)
        kind = DuplicateError if code == "DUPLICATE_VALUE" else CrmError
        raise kind(f"{method} {url.split('/data/')[-1]}: {response.status_code} {code} {message}")


def _decode(table: str, row: dict) -> dict:
    fields = MAPPING[table][1]
    return {"id": row["Id"]} | {name: f.decode(row.get(f.api_name)) for name, f in fields.items()}


def _condition(field: Field, value: Any) -> str:
    literal = field.literal if field.literal and value is not None else _literal
    return f"{field.api_name} = {literal(value)}"


def _literal(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def _error_of(response: requests.Response) -> tuple[str, str]:
    try:
        body = response.json()
        first = body[0] if isinstance(body, list) else body
        return first.get("errorCode", ""), first.get("message", "")
    except (ValueError, IndexError, AttributeError):
        return "", response.text[:300]
