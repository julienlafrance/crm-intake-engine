"""A stage change is always a proposal: it moves a deal, and others act on it."""

from __future__ import annotations

from datetime import date

from ..crm.base import STAGE_DATES
from ..resolution import account_key
from .context import Context
from .model import Proposal
from .wording import stage_label


def plan_stages(ctx: Context) -> None:
    for suggestion in ctx.extraction["stage_suggestions"]:
        _plan_stage(ctx, suggestion)


def _plan_stage(ctx: Context, suggestion: dict) -> None:
    suggestion, account, _ = ctx.questions.settle(suggestion)
    stage, quote = suggestion["stage"], suggestion["quote"]
    what = f"{suggestion['entity']} to {stage_label(stage)}"
    if account is None:
        holder = ctx.questions.holder(suggestion["entity"])
        if ctx.questions.asked_about(holder):
            ctx.questions.hold(holder, "stages", {**suggestion, "entity": holder})
            ctx.plan.ignore("stage", what, f'waits for the answer about "{holder}"', quote)
        else:
            ctx.plan.ignore("stage", what, ctx.not_certain(suggestion["entity"]), quote)
        return
    if account.get("stage") == stage:
        ctx.plan.ignore("stage", what, "already its stage", quote)
        return
    last_change = _last_stage_change(account)
    if last_change and ctx.source.anchor < last_change:  # an old note replayed must not move a deal backwards
        why = f"the source is older than the last stage change ({last_change.isoformat()})"
        ctx.plan.ignore("stage", what, why, quote)
        return
    ctx.propose(
        Proposal(
            "change_stage",
            ctx.key("change_stage", account_key(account["name"])),
            f"{ctx.source.label}: {account['name']}, stage {stage_label(account.get('stage'))} to {stage_label(stage)}",
            {
                "account_id": account["id"],
                "from": account.get("stage"),
                "to": stage,
                "date": ctx.source.anchor.isoformat(),
            },
            quote,
            target=account["name"],
            account_id=account["id"],
        )
    )


def _last_stage_change(account: dict) -> date | None:
    days = [date.fromisoformat(account[f]) for f in STAGE_DATES.values() if account.get(f)]
    return max(days, default=None)
