"""A CRM in memory, with the rules the engine relies on: unique fields, unknown fields refused, atomic writes."""

from __future__ import annotations

import copy
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from .base import TABLES, CrmError, DuplicateError, full_name


def _now() -> datetime:
    return datetime.now(UTC)


class MemoryCrm:
    def __init__(self, clock: Callable[[], datetime] = _now):
        self._rows: dict[str, dict[str, dict]] = {table: {} for table in TABLES}
        self._clock = clock
        self._lock = threading.RLock()  # two intakes of the same source race for its unique key

    def find(self, table: str, **equals: Any) -> list[dict]:
        self._check_fields(table, equals)
        with self._lock:
            rows = self._rows[table].values()
            return [copy.deepcopy(r) for r in rows if all(r[f] == value for f, value in equals.items())]

    def get(self, table: str, record_id: str) -> dict:
        with self._lock:
            return copy.deepcopy(self._row(table, record_id))

    def create(self, table: str, fields: dict) -> str:
        self._check_fields(table, fields, writing=True)
        with self._lock:
            self._check_unique(table, fields)
            number = len(self._rows[table]) + 1
            row = dict.fromkeys(TABLES[table].fields) | copy.deepcopy(fields) | {"id": f"{table}-{number:03d}"}
            self._rows[table][row["id"]] = row
            self._compute(table, row, number)
            return row["id"]

    def update(self, table: str, record_id: str, fields: dict) -> None:
        self._check_fields(table, fields, writing=True)
        with self._lock:
            row = self._row(table, record_id)
            self._check_unique(table, fields, except_id=record_id)
            row.update(copy.deepcopy(fields))
            self._compute(table, row)

    def upsert(self, table: str, unique_field: str, value: str, fields: dict) -> tuple[str, bool]:
        if unique_field not in TABLES[table].unique:
            raise CrmError(f"{table}.{unique_field} is not a unique field")
        with self._lock:
            found = self.find(table, **{unique_field: value})
            if found:
                self.update(table, found[0]["id"], fields)
                return found[0]["id"], False
            return self.create(table, {**fields, unique_field: value}), True

    def _row(self, table: str, record_id: str) -> dict:
        try:
            return self._rows[table][record_id]
        except KeyError:
            raise CrmError(f"no {table} with id {record_id!r}") from None

    def _check_fields(self, table: str, fields: dict, writing: bool = False) -> None:
        known = set(TABLES[table].fields) | (set() if writing else {"id", *TABLES[table].computed})
        unknown = sorted(set(fields) - known)
        if unknown:
            raise CrmError(f"{table}: field(s) unknown or read-only: {', '.join(unknown)}")

    def _check_unique(self, table: str, fields: dict, except_id: str | None = None) -> None:
        for field in TABLES[table].unique:
            value = fields.get(field)
            if value is not None and any(
                r[field] == value and r["id"] != except_id for r in self._rows[table].values()
            ):
                raise DuplicateError(f"{table}.{field} already holds {value!r}")

    def _compute(self, table: str, row: dict, number: int | None = None) -> None:
        if table == "contact":
            row["name"] = full_name(row)
        elif table == "proposal" and number is not None:
            row["name"] = f"P-{number:04d}"
        elif table == "source":
            row["modified_at"] = self._clock().isoformat()
