"""Process one source from end to end: lock, extraction, decision, writes.

The lock comes first and rests on a unique key, so a webhook delivered twice is processed once, even when both
deliveries arrive together. The same content stops there, before any call to a model. A failure releases the lock:
the source can be processed again. The note already written is found through the source, the rest through unique
keys or a comparison, so a retry leaves no duplicate.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from . import registry
from .crm import Crm, DuplicateError
from .execute import Written, execute
from .planning import Plan, Snapshot, companies_to_check, plan
from .resolution import CERTAIN, match
from .sources import Source
from .text import plain

PROCESSING = "processing:"
LOCK_LIFETIME = timedelta(minutes=15)  # an older lock is a crashed run


@dataclass
class Extraction:
    """An agent's answer, and the level of each name computed from what the agent really read."""

    content: dict
    levels: dict[str, tuple[str, list[str]]] = field(default_factory=dict)  # name -> (level, failed checks)


class Extractor(Protocol):
    def __call__(self, source: Source, crm: Crm, snapshot: Snapshot) -> Extraction: ...


@dataclass
class Result:
    source: Source
    status: str  # processed | already_processed | nothing_relevant
    version: int = 1
    plan: Plan | None = None
    written: Written | None = None


def process_source(
    crm: Crm,
    source: Source,
    extract: Extractor,
    look_up: Callable[[str], registry.Lookup] = registry.lookup,
) -> Result:
    lock = _take_lock(crm, source)
    if lock.taken_by_other:
        return Result(source, "already_processed", lock.version)

    def keep_note(note_id: str) -> None:
        """A note has no unique key: whoever processes the source again must find the one already written."""
        lock.note_id = note_id
        crm.update("source", lock.record_id, {"note_id": note_id})

    try:
        snapshot = Snapshot.load(crm)
        extraction = extract(source, crm, snapshot)
        suggestions = agent_suggestions(extraction, snapshot)
        unknown = companies_to_check(source, extraction.content, snapshot, suggestions)
        answers = {name: look_up(name) for name in unknown}
        decided = plan(source, extraction.content, snapshot, answers, suggestions)
        written = execute(crm, source, decided, snapshot, lock.note_id, on_note=keep_note)
        crm.update(
            "source",
            lock.record_id,
            {
                "content_hash": source.content_hash,
                "version": lock.version,
                "note_id": written.note_id,
                "extraction": json.dumps(extraction.content, ensure_ascii=False),
                "anchor": source.anchor.isoformat(),
            },
        )
    except Exception:
        crm.update("source", lock.record_id, {"content_hash": lock.previous_hash, "note_id": lock.note_id})
        raise
    status = "processed" if written.note_id else "nothing_relevant"
    return Result(source, status, lock.version, decided, written)


def agent_suggestions(extraction: Extraction, snapshot: Snapshot) -> dict[str, dict]:
    """The records an agent recognised behind names the engine cannot prove. Each becomes a question."""
    suggestions = {}
    for entity in extraction.content["entities"]:
        if entity.get("crm_record") and not is_proven(entity, snapshot):
            level, failed = extraction.levels.get(entity["name"], ("uncertain", []))
            suggestions[entity["name"]] = {
                "kind": "person" if entity["type"] == "person" else "company",
                "record": entity["crm_record"],
                "level": level,
                "failed_checks": failed,
                "justification": entity.get("justification") or "",
            }
    return suggestions


def is_proven(entity: dict, snapshot: Snapshot) -> bool:
    """The name is its record: same normalized name or alias; for a person, same full name or same address."""
    record = entity.get("crm_record")
    if not record:
        return False
    if entity["type"] == "person":
        address = (entity.get("email") or "").lower()
        same_address = address and any(
            (c.get("email") or "").lower() == address and c["name"] == record for c in snapshot.contacts
        )
        return plain(entity["name"]) == plain(record) or bool(same_address)
    found = match(entity["name"], snapshot.companies)
    return found.status == CERTAIN and found.names == [record]


# --- The lock --------------------------------------------------------------------------------------------


@dataclass
class _Lock:
    record_id: str = ""
    version: int = 1
    note_id: str | None = None
    previous_hash: str | None = None
    taken_by_other: bool = False


def _take_lock(crm: Crm, source: Source) -> _Lock:
    mark = PROCESSING + source.content_hash
    known = crm.find("source", key=source.identity)
    if not known:
        try:
            fields = {
                "key": source.identity,
                "origin": source.origin,
                "anchor": source.anchor.isoformat(),
                "content_hash": mark,
            }
            return _Lock(crm.create("source", fields))
        except DuplicateError:
            return _Lock(taken_by_other=True)
    record = known[0]
    in_progress = record["content_hash"] == mark and _is_recent(record["modified_at"])
    version = record["version"] or 0
    if record["content_hash"] == source.content_hash or in_progress:
        return _Lock(version=version or 1, taken_by_other=True)
    crm.update("source", record["id"], {"content_hash": mark})
    return _Lock(record["id"], version + 1, record["note_id"], record["content_hash"])


def _is_recent(timestamp: str) -> bool:
    when = datetime.fromisoformat(timestamp.replace("Z", "+00:00").replace("+0000", "+00:00"))
    return datetime.now(UTC) - when < LOCK_LIFETIME
