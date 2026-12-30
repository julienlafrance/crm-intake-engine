"""What one source led to, as text: written, proposed, left out, each with the sentence of the source."""

from __future__ import annotations

from .intake import Result
from .planning import Plan


def report(result: Result) -> list[str]:
    if result.plan is None:
        return ["Already processed: same content. No call to a model, nothing written."]
    plan, written = result.plan, result.written
    lines = [f"Company registry: {answer}" for answer in plan.registry]
    lines += _section("Written without asking", _written(plan, written.note_id))
    lines += _section("Proposed, waiting for a person", _proposed(result))
    lines += _section("Left out", _left_out(plan))
    if written.obsolete:
        lines.append(f"Obsolete, gone from the new version: {', '.join(written.obsolete)}")
    return lines


def _section(title: str, entries: list[tuple[str, str]]) -> list[str]:
    lines = [f"{title}:"]
    for text, quote in entries or [("nothing", "")]:
        lines.append(f"  - {text}")
        if quote:
            lines.append(f"      quote: {quote}")
    return lines


def _written(plan: Plan, note_id: str | None) -> list[tuple[str, str]]:
    entries = []
    if note_id:
        linked = [*sorted(plan.link_accounts), *sorted(plan.link_contacts)]
        entries.append((f"note linked to {', '.join(linked) or 'nothing yet'}", ""))
    entries += [(f"last contact of {c['name']}: {c['old'] or 'none'} to {c['new']}", "") for c in plan.last_contact]
    entries += [(f"fact recorded: {f['text']}", f["quote"]) for f in plan.facts_create]
    entries += [(f"known fact confirmed: {f['label']}", f["quote"]) for f in plan.facts_confirm]
    return entries


def _proposed(result: Result) -> list[tuple[str, str]]:
    known = {*result.written.already_proposed, *result.written.proposed_elsewhere}
    prefix = f"{result.source.label}: "
    return [(f"[{p.kind}] {p.text.removeprefix(prefix)}", p.quote) for p in result.plan.proposals if p.key not in known]


def _left_out(plan: Plan) -> list[tuple[str, str]]:
    entries = [(str(i), i.quote) for i in plan.ignored]
    entries += [(f"already on the account: {f['label']}", f["quote"]) for f in plan.facts_known]
    entries += [(f'{r["kind"]} "{r["what"]}": its quote is not in the source', r["quote"]) for r in plan.rejected]
    entries += [("instruction addressed to the tool, not followed", text) for text in plan.instructions]
    return entries
