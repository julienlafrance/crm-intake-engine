"""Facts are written without asking: they are internal and easy to correct. Only what they contradict is proposed.

A fact already known is confirmed, not repeated. A figure or a process kind equal to the account's own field
writes nothing; a different one becomes a proposal to update the field.
"""

from __future__ import annotations

import re
from dataclasses import asdict

from rapidfuzz import fuzz

from ..keys import KEYED_FACT_TYPES, fact_key, round_significant
from ..resolution import account_key
from ..sources import source_link
from ..text import plain
from .context import Context
from .model import Proposal
from .questions import AMBIGUOUS, UNCERTAIN
from .wording import euros

SAME_TEXT = 85  # token_set_ratio of two facts of the same account and type
MIN_COMPARABLE_WORDS = 3  # below, only identical texts are the same fact
MAX_TEXT = 255
FIGURE_FIELDS = {"revenue": "revenue", "ebitda": "EBITDA", "capex": "CAPEX"}
PROCESS_KINDS = {
    "primary": "primary",
    "primaire": "primary",
    "secondary": "secondary",
    "secondaire": "secondary",
    "tertiary": "tertiary",
    "tertiaire": "tertiary",
}


def plan_facts(ctx: Context) -> None:
    for fact in ctx.extraction["facts"]:
        _plan_fact(ctx, fact)


def _plan_fact(ctx: Context, fact: dict) -> None:
    account, contact = ctx.names.subject(fact["entity"])
    creation = None if account else ctx.new_companies.about(fact["entity"], ctx.extraction["entities"])
    if creation is not None:
        _add_to_creation(ctx, creation, fact)
        return
    fact, account, contact = ctx.questions.settle(fact)
    if account is None:
        holder = ctx.questions.holder(fact["entity"])
        if ctx.questions.asked_about(holder):
            _hold(ctx, fact, holder)
        else:
            ctx.plan.ignore("fact", fact["text"], ctx.not_certain(fact["entity"]), fact["quote"])
        return
    ctx.plan.link_accounts.setdefault(account["name"], account["id"])
    if _compared_with_field(ctx, fact, account):
        return
    record = _record(ctx, fact, account["id"], contact["id"] if contact else None)
    if fact["type"] in KEYED_FACT_TYPES:
        _plan_keyed(ctx, fact, account, record)
    else:
        _plan_free_text(ctx, fact, account, record)


def _record(ctx: Context, fact: dict, account_id: str | None, contact_id: str | None = None) -> dict:
    day = ctx.source.anchor.isoformat()
    return {
        "account_id": account_id,
        "contact_id": contact_id,
        "type": fact["type"],
        "text": fact["text"][:MAX_TEXT],
        "classification": fact.get("classification") or "internal",
        "date": day,
        "last_confirmed": day,
        "period": fact.get("period"),
        "unit": fact.get("unit"),
        **_evidence(ctx, fact),
    }


def _evidence(ctx: Context, fact: dict) -> dict:
    """What a person needs to check a fact that nobody validates. A replayed fact brings its own link."""
    link = fact.get("link") or asdict(source_link(ctx.source, fact["quote"]))
    return {"quote": fact["quote"], "source_url": link["url"], "spoken_at": link["spoken_at"]}


# --- Facts whose company is not certain yet ----------------------------------------------------------------


def _add_to_creation(ctx: Context, creation: Proposal, fact: dict) -> None:
    """A fact about a company proposed for creation is written with it, once approved."""
    linked = fact.get("linked_entity")
    if linked:
        how, record = ctx.questions.linked_company(linked)
        if how in (UNCERTAIN, AMBIGUOUS) and fact["type"] in KEYED_FACT_TYPES:
            why = f'linked company "{linked}" uncertain, not written with the creation'
            ctx.plan.ignore("fact", fact["text"], why, fact["quote"])
            return
        linked = record or linked
    values = {k: v for k, v in _record(ctx, fact, None).items() if k not in ("account_id", "contact_id")}
    if fact["type"] in KEYED_FACT_TYPES:
        key = _key(ctx, fact, creation.values["name"], linked)
        if key is None:
            return
        values["key"] = key
    creation.values["facts"].append(values)


def _hold(ctx: Context, fact: dict, holder: str) -> None:
    extra = {}
    if fact.get("linked_entity") and fact["type"] in KEYED_FACT_TYPES:
        how, record = ctx.questions.linked_company(fact["linked_entity"])
        if how == AMBIGUOUS:
            why = f'linked company "{fact["linked_entity"]}" ambiguous (several records), dropped'
            ctx.plan.ignore("fact", fact["text"], why, fact["quote"])
            return
        if record:
            extra = {"linked_record": record} | ({"linked_to_confirm": True} if how == UNCERTAIN else {})
    ctx.questions.hold(holder, "facts", {**fact, "entity": holder, **extra})
    ctx.plan.ignore("fact", fact["text"], f'waits for the answer about "{holder}"', fact["quote"])


# --- Facts about a certain company -------------------------------------------------------------------------


def _compared_with_field(ctx: Context, fact: dict, account: dict) -> bool:
    """True when the account already has a field for this fact: known, or proposed as an update."""
    if fact["type"] == "figure":
        field, value = fact.get("indicator"), fact.get("value")
        if field not in FIGURE_FIELDS or value is None or account.get(field) is None:
            return False
        current, label = float(account[field]), FIGURE_FIELDS[field]
        if round_significant(current) == round_significant(float(value)):
            _already_known(ctx, fact, f"{account['name']}: {label} {euros(value)}")
        else:
            period = f" ({fact['period']})" if fact.get("period") else ""
            _propose_update(ctx, fact, account, field, value, f"{label} {euros(current)} to {euros(value)}{period}")
        return True
    if fact["type"] == "process" and account.get("process"):
        kinds = {PROCESS_KINDS[w] for w in re.findall(r"[a-z]+", plain(fact["text"])) if w in PROCESS_KINDS}
        if len(kinds) != 1:
            return False
        kind = kinds.pop()
        if kind == account["process"]:
            _already_known(ctx, fact, f"{account['name']}: {kind} process")
        else:
            change = f"process {account['process']} to {kind}"
            _propose_update(ctx, fact, account, "process", kind, change)
        return True
    return False


def _already_known(ctx: Context, fact: dict, label: str) -> None:
    ctx.plan.facts_known.append({"label": label, "quote": fact["quote"]})


def _propose_update(ctx: Context, fact: dict, account: dict, field: str, value, change: str) -> None:
    ctx.propose(
        Proposal(
            "update_field",
            ctx.key("update_field", f"{account_key(account['name'])}|{field}"),
            f"{ctx.source.label}: {account['name']}, {change}",
            {"account_id": account["id"], "field": field, "old": account[field], "new": value},
            fact["quote"],
            target=account["name"],
            account_id=account["id"],
        )
    )


def _plan_keyed(ctx: Context, fact: dict, account: dict, record: dict) -> None:
    linked = fact.get("linked_entity")
    if linked:
        how, name = ctx.questions.linked_company(linked)
        if how in (UNCERTAIN, AMBIGUOUS):
            _uncertain_link(ctx, fact, account, how, name)
            return
        linked = name or linked
    key = _key(ctx, fact, account["name"], linked)
    if key is None or key in ctx.plan.fact_keys:
        return
    known = next((f for f in ctx.crm.facts if f.get("key") == key), None)
    if known:
        _confirm(ctx, known, fact, account, key)
    else:
        ctx.plan.facts_create.append({**record, "key": key})


def _uncertain_link(ctx: Context, fact: dict, account: dict, how: str, name: str | None) -> None:
    """A name heard wrong never goes into a key: the fact waits, or is dropped when no question can carry it."""
    linked = fact["linked_entity"]
    holder = ctx.questions.holder(linked)
    if how == UNCERTAIN and ctx.questions.asked_about(holder):
        held = {**fact, "linked_entity": holder, "subject_record": account["name"]}
        ctx.questions.hold(holder, "facts", held)
        why = f'linked company "{linked}" uncertain, waits for the answer about "{holder}"'
    else:
        guess = f"{name}?" if name else "several records"
        why = f'linked company "{linked}" uncertain ({guess}), and no question can carry it'
    ctx.plan.ignore("fact", fact["text"], why, fact["quote"])


def _key(ctx: Context, fact: dict, account: str, linked: str | None) -> str | None:
    try:
        return fact_key(fact["type"], account, linked, fact.get("indicator"), fact.get("value"))
    except ValueError as error:
        ctx.plan.ignore("fact", fact["text"], str(error), fact["quote"])
        return None


def _plan_free_text(ctx: Context, fact: dict, account: dict, record: dict) -> None:
    def same(other: dict) -> bool:
        return (
            other["account_id"] == account["id"]
            and other["type"] == fact["type"]
            and same_text(other.get("text") or "", fact["text"])
        )

    known = next(filter(same, ctx.crm.facts), None)
    if known:
        _confirm(ctx, known, fact, account, None)
    elif not any(map(same, ctx.plan.facts_create)):
        ctx.plan.facts_create.append(record)


def _confirm(ctx: Context, known: dict, fact: dict, account: dict, key: str | None) -> None:
    label = f"{account['name']}: {fact['text']}"
    ctx.plan.facts_confirm.append({"id": known["id"], "label": label, "key": key, **_evidence(ctx, fact)})


def same_text(a: str, b: str) -> bool:
    significant = min(sum(len(word) > 2 for word in plain(text).split()) for text in (a, b))
    if significant < MIN_COMPARABLE_WORDS:
        return plain(a) == plain(b)
    return fuzz.token_set_ratio(plain(a), plain(b)) >= SAME_TEXT
