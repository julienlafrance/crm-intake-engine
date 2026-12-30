"""A promise with a time expression becomes a proposed task. The date is computed here, never by the model."""

from __future__ import annotations

from ..dates import compute_due_date
from ..resolution import account_key
from ..text import plain
from .context import Context
from .model import Proposal
from .wording import ACTION_LABELS, topic_in_subject

MAX_SUBJECT = 255


def plan_commitments(ctx: Context) -> None:
    for commitment in ctx.extraction["commitments"]:
        _plan_commitment(ctx, commitment)


def _plan_commitment(ctx: Context, commitment: dict) -> None:
    what, quote = commitment["expression"], commitment["quote"]
    if plain(commitment["entity"]) in ctx.not_created_yet:
        why = f'"{commitment["entity"]}" depends on a creation that is not approved yet'
        ctx.plan.ignore("commitment", what, why, quote)
        return
    commitment, account, contact = ctx.questions.settle(commitment, person_is_enough=True)
    if account is None and contact is None:
        holder = ctx.questions.holder(commitment["entity"])
        if ctx.questions.asked_about(holder):
            ctx.questions.hold(holder, "commitments", {**commitment, "entity": holder})
            ctx.plan.ignore("commitment", what, f'waits for the answer about "{holder}"', quote)
        else:
            ctx.plan.ignore("commitment", what, ctx.not_certain(commitment["entity"]), quote)
        return
    ctx.propose(_task(ctx, commitment, account, contact))


def _task(ctx: Context, commitment: dict, account: dict | None, contact: dict | None) -> Proposal:
    account_id, contact_id = (account or {}).get("id"), (contact or {}).get("id")
    who = (contact or account)["name"]
    action = ACTION_LABELS[commitment["action"]]
    due = compute_due_date(commitment["expression"], ctx.source.anchor)
    when = f"due {due.isoformat()}" if due else f'date to set ("{commitment["expression"]}" not recognised)'
    responsible = ctx.crm.member_name((contact or {}).get("owner_id"))
    description = [commitment["topic"], f'Source: {ctx.source.label}, "{commitment["quote"]}"']
    if account:
        description.append(f"Account: {account['name']}")
    target = f"contact:{contact_id}" if contact else account_key(account["name"])
    return Proposal(
        "create_task",
        ctx.key("create_task", f"{target}|{commitment['action']}"),
        f"{ctx.source.label}: {action.lower()} {who}, {when}"
        + (f", for {responsible}" if responsible else "")
        + f": {commitment['topic']}",
        {
            "subject": f"{action} {who}: {topic_in_subject(commitment['topic'], ctx.crm)}"[:MAX_SUBJECT],
            "due_date": due.isoformat() if due else None,
            "contact_id": contact_id,
            "account_id": account_id,
            "kind": commitment["action"],
            "responsible": responsible,
            "description": "\n".join(description),
        },
        commitment["quote"],
        target=who,
        account_id=account_id,
        contact_id=contact_id,
        owner_id=(contact or {}).get("owner_id"),
    )
