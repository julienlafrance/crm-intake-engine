"""Command line: what an orchestrator calls. Each command is one step; the decisions stay in the engine.

    crm-intake process call.json          a recorded call (JSON payload)
    crm-intake process note.md            a typed note (front matter: date, author, title)
    crm-intake process --kind mail m.json a mail (Microsoft Graph message)
    crm-intake apply PROPOSAL_ID          apply one approved proposal
    crm-intake apply-approved             apply every approved proposal
    crm-intake coverage [--dry-run]       remind the team of silent contacts

The CRM is Salesforce (SF_DOMAIN, SF_CLIENT_ID, SF_CLIENT_SECRET); `process` also calls the Claude API.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .apply import apply, approved
from .config import today
from .coverage import DUE, PLANNED, REMINDED, run_coverage
from .crm import Crm, CrmError
from .intake import Extractor, process_source
from .report import report
from .sources import Source, from_call, from_mail, from_note_file, ignored_reason


def main(argv: list[str] | None = None, crm: Crm | None = None, extract: Extractor | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.run(args, crm or _salesforce(), extract)
    except CrmError as error:
        print(f"CRM error: {error}", file=sys.stderr)
        return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="crm-intake")
    commands = parser.add_subparsers(required=True)
    process = commands.add_parser("process", help="process one call, note or mail")
    process.add_argument("file", nargs="?", help="source file")
    process.add_argument("--from-env", metavar="NAME", help="read the source from an environment variable")
    process.add_argument("--kind", choices=("call", "note", "mail"), help="default: note for .md, else call")
    process.set_defaults(run=_process)
    one = commands.add_parser("apply", help="apply one approved proposal")
    one.add_argument("proposal")
    one.set_defaults(run=_apply)
    commands.add_parser("apply-approved", help="apply every approved proposal").set_defaults(run=_apply_approved)
    coverage = commands.add_parser("coverage", help="remind the team of contacts silent for too long")
    coverage.add_argument("--dry-run", action="store_true")
    coverage.set_defaults(run=_coverage)
    return parser


def _salesforce() -> Crm:
    from .crm.salesforce import SalesforceCrm

    return SalesforceCrm.from_env()


def _process(args: argparse.Namespace, crm: Crm, extract: Extractor | None) -> int:
    source = _read_source(args)
    if isinstance(source, str):
        print(source)
        return 0
    if extract is None:
        from .agents import AgentExtractor

        extract = AgentExtractor()
    result = process_source(crm, source, extract)
    print(f"{source.label}: {result.status}, version {result.version}")
    print("\n".join(report(result)))
    return 0


def _read_source(args: argparse.Namespace) -> Source | str:
    """The source, or the sentence that says why it is dropped."""
    if bool(args.file) == bool(args.from_env):
        raise SystemExit("process: give a file, or --from-env")
    content = os.environ.get(args.from_env, "") if args.from_env else Path(args.file).read_text(encoding="utf-8")
    kind = args.kind or ("note" if (args.file or "").endswith(".md") else "call")
    if kind == "note":
        return from_note_file(content)
    payload = json.loads(content)
    if kind == "call":
        return from_call(payload)
    reason = ignored_reason(payload)
    return f"Mail dropped before any model: {reason}" if reason else from_mail(payload)


def _apply(args: argparse.Namespace, crm: Crm, _: Extractor | None) -> int:
    outcome = apply(crm, args.proposal)
    print(outcome.message)
    return 1 if outcome.outcome == "error" else 0


def _apply_approved(args: argparse.Namespace, crm: Crm, _: Extractor | None) -> int:
    outcomes = [apply(crm, proposal_id) for proposal_id in approved(crm)]
    print("\n".join(o.message for o in outcomes) or "no approved proposal is waiting")
    return 1 if any(o.outcome == "error" for o in outcomes) else 0


def _coverage(args: argparse.Namespace, crm: Crm, _: Extractor | None) -> int:
    result = run_coverage(crm, today(), dry_run=args.dry_run)
    print(f"Reminder: {', '.join(result.names(DUE)) or 'none'}")
    print(f"Reminder still open: {', '.join(result.names(REMINDED)) or 'none'}")
    planned = [f"{o.contact['name']}, {o.activity}" for o in result.overdue if o.state == PLANNED]
    print(f"Already planned: {'; '.join(planned) or 'none'}")
    return 0
