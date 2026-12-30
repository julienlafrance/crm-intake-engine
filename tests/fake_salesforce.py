"""A Salesforce org reduced to what the client sends: its REST calls and its one form of SOQL.

It checks the shape of the requests and the unique fields. It is not Salesforce: permissions, validation rules,
field lengths and limits are not simulated.
"""

from __future__ import annotations

import itertools
import json
import re
from datetime import UTC, datetime
from types import SimpleNamespace
from urllib.parse import unquote

from crm_intake.crm.base import TABLES
from crm_intake.crm.salesforce import MAPPING, SalesforceCrm

UNIQUE = {MAPPING[t][0]: [MAPPING[t][1][f].api_name for f in TABLES[t].unique] for t in TABLES}
COLUMNS = {
    api: {"Id", *(f.api_name for f in fields.values())} | {f.write_name for f in fields.values() if f.write_name}
    for api, fields in MAPPING.values()
}
SELECT = re.compile(r"SELECT (?P<columns>[\w, ]+) FROM (?P<object>\w+)(?: WHERE (?P<where>.+))?")
CONDITION = re.compile(r"(\w+) = (null|true|false|\d{4}-\d\d-\d\d|'(?:[^'\\]|\\.)*')(?: AND |$)")
PAGE = 5


class FakeOrg:
    """Plays a `requests.Session`."""

    def __init__(self):
        self.headers, self.calls, self.rows, self.pages = {}, [], {api: {} for api in COLUMNS}, {}
        self.ids = itertools.count(1)

    def post(self, url, **_):
        return answer(200, {"instance_url": "https://org.my.salesforce.com", "access_token": "token"})

    def request(self, method, url, params=None, json=None, **_):
        self.calls.append((method, url, params or json))
        path = url.split("/services/data/v67.0/")[1].split("/")
        if path[0] == "query":
            return self.page(self.select(params["q"])) if params else self.pages.pop(path[1])
        api, rest = path[1], path[2:]
        unknown = set(json) - COLUMNS[api] - {"ShareType", "Visibility"}
        if unknown:
            return refusal("INVALID_FIELD", str(unknown))
        if method == "POST":
            return self.insert(api, json)
        if len(rest) == 1:
            return self.patch(api, self.rows[api].get(rest[0]), json)
        field, value = rest[0], unquote(rest[1])
        found = next((r for r in self.rows[api].values() if r.get(field) == value), None)
        return self.patch(api, found, json) if found else self.insert(api, json | {field: value})

    def insert(self, api, body):
        if self.taken(api, body):
            return refusal("DUPLICATE_VALUE", "duplicate value found")
        row = {"Id": f"{api}-{next(self.ids)}"}
        self.rows[api][row["Id"]] = row
        self.write(api, row, body)
        return answer(201, {"id": row["Id"]})

    def patch(self, api, row, body):
        if row is None:
            return refusal("NOT_FOUND", "no such record", 404)
        if self.taken(api, body, row["Id"]):
            return refusal("DUPLICATE_VALUE", "duplicate value found")
        self.write(api, row, body)
        return answer(204)

    def taken(self, api, body, own_id=None):
        rows = [r for r in self.rows[api].values() if r["Id"] != own_id]
        return any(body.get(f) is not None and r.get(f) == body[f] for f in UNIQUE[api] for r in rows)

    def write(self, api, row, body):
        row |= json.loads(json.dumps(body)) | {"LastModifiedDate": f"{datetime.now(UTC):%Y-%m-%dT%H:%M:%S}.000+0000"}
        if api == "Contact":
            row["Name"] = " ".join(filter(None, (row.get("FirstName"), row.get("LastName"))))
        elif api == "Task":
            row["IsClosed"] = row.get("Status") == "Completed"
        elif api == "Proposal__c":
            row.setdefault("Name", f"P-{len(self.rows[api]):04d}")

    def select(self, soql):
        query = SELECT.fullmatch(soql)
        assert query, soql
        columns = query["columns"].split(", ")
        assert set(columns) <= COLUMNS[query["object"]] | {"Id"}, soql
        conditions = CONDITION.findall(query["where"] or "")
        assert query["where"] is None or CONDITION.sub("", query["where"]) == "", soql
        rows = self.rows[query["object"]].values()
        kept = [r for r in rows if all(r.get(field) == parse(value) for field, value in conditions)]
        return [{c: r.get(c) for c in columns} for r in kept]

    def page(self, rows):
        body = {"records": rows[:PAGE], "done": len(rows) <= PAGE}
        if not body["done"]:
            key = f"next-{next(self.ids)}"
            self.pages[key] = self.page(rows[PAGE:])
            body["nextRecordsUrl"] = f"/services/data/v67.0/query/{key}"
        return answer(200, body)


def parse(literal):
    if literal[0] == "'":
        return re.sub(r"\\(.)", r"\1", literal[1:-1])
    return {"null": None, "true": True, "false": False}.get(literal, literal)


def answer(status, body=None):
    return SimpleNamespace(status_code=status, json=lambda: body, text=json.dumps(body))


def refusal(code, message, status=400):
    return answer(status, [{"errorCode": code, "message": message}])


def salesforce() -> tuple[SalesforceCrm, FakeOrg]:
    org = FakeOrg()
    return SalesforceCrm("https://org.my.salesforce.com", "id", "secret", session=org), org
