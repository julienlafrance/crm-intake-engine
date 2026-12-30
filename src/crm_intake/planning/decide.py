"""`plan()`: from an extraction to a decision. Pure: it reads a snapshot and writes nothing.

The rule is what a mistake would cost. What is quoted, on a proven name, and easy to correct by hand is written: the
note and its links, facts, the date of the last contact. What is uncertain, or changes a deal, is proposed to a
person. The steps run in this order because each relies on the one before: names, then what is said about them.
"""

from __future__ import annotations

from ..extraction import ELEMENTS, check_quotes, describe, planted_instructions, quotes_an_instruction
from ..registry import Lookup
from ..sources import Source
from ..text import plain
from .commitments import plan_commitments
from .companies import propose_new_companies
from .context import Context
from .entities import plan_entities, record_meetings
from .facts import plan_facts
from .model import Plan, Snapshot
from .names import Names
from .questions import Questions
from .stages import plan_stages


def plan(
    source: Source,
    extraction: dict,
    crm: Snapshot,
    registry: dict[str, Lookup] | None = None,
    suggestions: dict[str, dict] | None = None,
) -> Plan:
    """Decide what one source writes, proposes and leaves out.

    registry: the answers for the names of `companies_to_check()`; without one, no creation is proposed.
    suggestions: the records the agent recognised behind names it could not prove; each is only ever a question.
    """
    decided = Plan()
    extraction, decided.rejected = check_quotes(extraction, source.text)
    extraction = _drop_untrusted(source, extraction, decided)
    names = Names(source, extraction, crm)
    ctx = Context(
        source=source,
        extraction=extraction,
        crm=crm,
        plan=decided,
        names=names,
        questions=Questions(source, names, crm),
        new_companies=propose_new_companies(source, extraction, crm, names, decided, registry or {}, suggestions or {}),
        registry=registry or {},
        suggestions=suggestions or {},
    )
    plan_entities(ctx)
    record_meetings(ctx)
    plan_facts(ctx)
    plan_stages(ctx)
    plan_commitments(ctx)
    _finish(ctx)
    return decided


def _drop_untrusted(source: Source, extraction: dict, decided: Plan) -> dict:
    """Remove what a mail may not decide: a stage change from outside, anything drawn from a planted instruction."""
    if source.origin == "mail":
        decided.instructions = planted_instructions(extraction, source.text)
    if not source.may_change_stage:
        for s in extraction["stage_suggestions"]:
            what = f"{s['entity']} to {s['stage']}"
            decided.ignore("stage", what, "a mail from outside never changes a stage", s["quote"])
        extraction = {**extraction, "stage_suggestions": []}
    for kind, label in ELEMENTS.items():
        if kind == "entities":
            continue
        kept = []
        for element in extraction[kind]:
            if quotes_an_instruction(element["quote"], decided.instructions):
                why = "drawn from an instruction addressed to the tool"
                decided.ignore(label, describe(element), why, element["quote"])
            else:
                kept.append(element)
        extraction = {**extraction, kind: kept}
    return extraction


def _finish(ctx: Context) -> None:
    ctx.questions.finish()
    ctx.new_companies.finish()
    by_key = {}
    for proposal in ctx.plan.proposals:  # two mentions of one change in a source are one proposal
        by_key.setdefault(proposal.key, proposal)
    ctx.plan.proposals = list(by_key.values())
    searched = {plain(e["name"]): e.get("justification") or "" for e in ctx.extraction["entities"]}
    for proposal in ctx.plan.proposals:
        if proposal.kind in ("create_contact", "create_account") and proposal.level is None:
            proposal.level = "new"
            proposal.justification = searched.get(plain(proposal.target), "")
