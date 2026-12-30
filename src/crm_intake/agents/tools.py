"""What an agent can do: read the CRM. This closed list is the security boundary, not the prompt.

There is no write tool, no file, no shell and no network tool to misuse, whatever a source tells the model. Each
read is recorded with the record it reached: the engine later checks a justification against it.
"""

from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz import fuzz

from ..planning import Snapshot
from ..planning.wording import SUBTYPE_LABELS, euros, stage_label
from ..resolution import CERTAIN, match, normalize_name
from ..text import plain, plural

MAX_RESULTS = 5
MIN_SIMILARITY = 60
MAX_FACTS = 20

DESCRIPTIONS = {
    "search_companies": "Up to five companies of the CRM whose name or alias looks like the given one, spelling "
    "and transcription errors included, with their type, stage and sector.",
    "search_people": "Up to five people of the CRM whose name looks like the given one, with their role and "
    "company. A first or last name alone returns everyone who has it.",
    "read_record": "The full record of one company or person (exact name, alias or close name) and its known "
    "facts. Required before matching a name to a record it does not equal.",
    "list_people": "The people of the CRM attached to one company, with their role and address.",
}
PARAMETERS = {
    "name": "The name to look for as written or heard, or the exact name of a record.",
    "why": "One short sentence: what you are looking for, and why.",
}
TOOL_NAMES = tuple(DESCRIPTIONS)


@dataclass(frozen=True)
class Read:
    """One tool call: its result, and the single record it reached, if any."""

    tool: str
    name: str
    why: str
    text: str
    record: str | None = None
    evidence: str = ""  # what the record says that is its own: sector, description, facts
    failed: bool = False


class ReadTools:
    """The tools of one run, on one snapshot of the CRM. A read already done is answered from memory."""

    def __init__(self, crm: Snapshot):
        self.crm = crm
        self.reads: list[Read] = []
        self._memory: dict[tuple[str, str], tuple[str, str | None, str, bool]] = {}

    def call(self, tool: str, name: str, why: str = "") -> Read:
        """Never raises: a failed read is told to the agent, and recorded."""
        key = (tool, plain(name))
        if key not in self._memory:
            if tool not in TOOL_NAMES:
                self._memory[key] = (f"unknown tool: {tool}", None, "", True)
            else:
                self._memory[key] = (*getattr(self, f"_{tool}")(name), False)
        self.reads.append(Read(tool, name, why, *self._memory[key]))
        return self.reads[-1]

    # Each tool returns (text for the model, name of the record when there is exactly one, its evidence).

    def _search_companies(self, name: str) -> tuple[str, None, str]:
        found = [m.known.record for m in match(name, self.crm.companies).matches]
        found += [a for a in _closest(name, self.crm.accounts, _company_likeness) if a not in found]
        lines = [self._account_line(a) for a in found[:MAX_RESULTS]]
        return "\n".join(lines) or f'No company of the CRM looks like "{name}".', None, ""

    def _search_people(self, name: str) -> tuple[str, None, str]:
        found = [c for c in self.crm.contacts if plain(name) in _person_names(c)]
        found += [c for c in _closest(name, self.crm.contacts, _person_likeness) if c not in found]
        lines = [self._contact_line(c) for c in found[:MAX_RESULTS]]
        return "\n".join(lines) or f'No one in the CRM looks like "{name}".', None, ""

    def _list_people(self, name: str) -> tuple[str, None, str]:
        found = match(name, self.crm.companies)
        if len(found.records) != 1:
            return f'"{name}" is not one company of the CRM.', None, ""
        people = [c for c in self.crm.contacts if c["account_id"] == found.records[0]["id"]]
        lines = [self._contact_line(c) + (f" ({c['email']})" if c.get("email") else "") for c in people]
        return "\n".join(lines) or f"No one is attached to {found.names[0]}.", None, ""

    def _read_record(self, name: str) -> tuple[str, str | None, str]:
        companies = match(name, self.crm.companies)
        people = [c for c in self.crm.contacts if plain(name) in _person_names(c)]
        if companies.status != CERTAIN and people:  # a proven company wins over a person's last name
            if len(people) > 1:
                return self._several(name, [self._contact_line(c) for c in people])
            return self._person_card(people[0]), people[0]["name"], self._evidence(people[0], "contact_id")
        if not companies.records:
            return f'No record under "{name}".', None, ""
        if len(companies.records) > 1:
            return self._several(name, [self._account_line(a) for a in companies.records])
        account = companies.records[0]
        warning = "" if companies.status == CERTAIN else f'To confirm: "{name}" is not the name of this record. '
        return warning + self._account_card(account), account["name"], self._evidence(account, "account_id")

    @staticmethod
    def _several(name: str, lines: list[str]) -> tuple[str, None, str]:
        return f'Several records match "{name}"; give the full name:\n' + "\n".join(lines), None, ""

    def _evidence(self, record: dict, link: str) -> str:
        facts = [f["text"] for f in self.crm.facts if f[link] == record["id"]]
        return " ".join(filter(None, [record.get("sector"), record.get("description"), record.get("title"), *facts]))

    def _account_line(self, account: dict) -> str:
        aliases = f"; aliases: {', '.join(account['aliases'])}" if account.get("aliases") else ""
        return f"- {account['name']} ({_status(account)}; sector: {account.get('sector') or 'unknown'}{aliases})"

    def _contact_line(self, contact: dict) -> str:
        company = (self.crm.account_of(contact) or {}).get("name", "no company")
        return f"- {contact['name']}, {contact.get('title') or 'role unknown'} at {company}"

    def _account_card(self, account: dict) -> str:
        figures = [f"{f} {euros(account[f])}" for f in ("revenue", "ebitda", "capex") if account.get(f)]
        parts = [
            self._account_line(account)[2:],
            account.get("description") or "no description",
            ", ".join(figures) or "no figure",
            f"process: {account.get('process') or 'unknown'}",
        ]
        facts = [f for f in self.crm.facts if f["account_id"] == account["id"]]
        return "; ".join(parts) + "\n" + _fact_lines(facts)

    def _person_card(self, contact: dict) -> str:
        facts = [f for f in self.crm.facts if f["contact_id"] == contact["id"]]
        last = contact.get("last_contact") or "unknown"
        return f"{self._contact_line(contact)[2:]}; last contact: {last}\n" + _fact_lines(facts)


def crm_lists(crm: Snapshot) -> dict[str, str]:
    """Every company and person, given to the agent with the source so that exact names need no search."""
    companies = [
        f"- {a['name']} ({a.get('kind') or 'unknown'}"
        + (f"; aliases: {', '.join(a['aliases'])}" if a.get("aliases") else "")
        + ")"
        for a in sorted(crm.accounts, key=lambda a: a["name"])
    ]
    people = [
        f"- {c['name']} ({(crm.account_of(c) or {}).get('name', 'no company')})"
        for c in sorted(crm.contacts, key=lambda c: c["name"])
    ]
    return {"companies": "\n".join(companies) or "(none)", "people": "\n".join(people) or "(none)"}


def _status(account: dict) -> str:
    if account.get("kind") == "prospect":
        return f"prospect, stage {stage_label(account.get('stage'))}"
    return SUBTYPE_LABELS.get(account.get("subtype"), "partner")


def _fact_lines(facts: list[dict]) -> str:
    if not facts:
        return "Known facts: none"
    lines = [f"- [{f['type']}, {f['date']}] {f['text']}" for f in facts[:MAX_FACTS]]
    return f"{plural(len(facts), 'known fact')}:\n" + "\n".join(lines)


def _closest(name: str, records: list[dict], likeness) -> list[dict]:
    scored = sorted(((likeness(name, r), r["name"], r) for r in records), key=lambda x: (-x[0], x[1]))
    return [record for score, _, record in scored if score >= MIN_SIMILARITY]


def _company_likeness(name: str, account: dict) -> float:
    wanted = normalize_name(name)
    best = 0.0
    for known in filter(None, map(normalize_name, [account["name"], *(account.get("aliases") or ())])):
        best = max(best, fuzz.token_sort_ratio(wanted, known))
        if len(wanted.split()) == 1:  # one word heard: compare it with each word of the name
            best = max([best, *(fuzz.ratio(wanted, word) for word in known.split() if len(word) >= 4)])
    return best


def _person_names(contact: dict) -> set[str]:
    return {plain(contact.get(f)) for f in ("name", "first_name", "last_name")}


def _person_likeness(name: str, contact: dict) -> float:
    wanted = plain(name)
    if len(wanted.split()) == 1:
        return max(fuzz.ratio(wanted, plain(contact.get(f))) for f in ("first_name", "last_name"))
    return fuzz.token_sort_ratio(wanted, plain(contact["name"]))
