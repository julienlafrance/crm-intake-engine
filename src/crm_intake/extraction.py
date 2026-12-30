"""The contract with the extraction agents, and the checks that need no judgement.

An agent returns entities, facts, stage suggestions and commitments (`contracts/extraction.v1.json`). Every
element carries a quote. The engine keeps an element only if its quote is in the source, word for word.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files
from typing import Any

import jsonschema

from .text import plain, words

ELEMENTS = {"entities": "entity", "facts": "fact", "stage_suggestions": "stage", "commitments": "commitment"}
MIN_QUOTE = 3  # characters
MIN_STATEMENT = 2  # words: a single word can name a company, it supports no statement about it


@lru_cache(maxsize=1)
def _contract() -> dict:
    return json.loads((files("crm_intake") / "contracts" / "extraction.v1.json").read_text(encoding="utf-8"))


def contract(origin: str = "mail") -> dict:
    """The JSON schema of an extraction. Only a mail can carry instructions planted for the tool."""
    schema = json.loads(json.dumps(_contract()))
    if origin != "mail":
        schema["properties"].pop("detected_instructions")
    return schema


def contract_errors(extraction: Any, accounts: set[str], contacts: set[str]) -> list[str]:
    """What makes an answer unusable: the schema, a CRM record that does not exist, a level that contradicts it."""
    validator = jsonschema.Draft202012Validator(contract())
    errors = [
        f"{'/'.join(map(str, error.absolute_path)) or '(root)'}: {error.message}"
        for error in validator.iter_errors(extraction)
    ]
    if errors:
        return errors[:5]
    for entity in extraction["entities"]:
        name, record, level = entity["name"], entity["crm_record"], entity["level"]
        known, kind = (contacts, "people") if entity["type"] == "person" else (accounts, "companies")
        if record and record not in known:
            errors.append(f'"{name}": there is no CRM record "{record}" ({kind})')
        if level == "verified" and not record:
            errors.append(f'"{name}": level "verified" without a crm_record')
        if level == "new" and record:
            errors.append(f'"{name}": level "new" with the record "{record}"')
    return errors


def check_quotes(extraction: dict, text: str) -> tuple[dict, list[dict]]:
    """Split an extraction into what quotes the source and what does not.

    Case, accents, punctuation and white space are ignored; the words are not. Nothing here checks that the
    quote supports the statement: only a person can.
    """
    source = f" {words(text)} "
    kept, rejected = dict(extraction), []
    for kind, label in ELEMENTS.items():
        kept[kind] = []
        for element in extraction.get(kind, []):
            quote = words(element.get("quote"))
            long_enough = len(quote) >= MIN_QUOTE and (kind == "entities" or len(quote.split()) >= MIN_STATEMENT)
            if long_enough and f" {quote} " in source:
                kept[kind].append(element)
            else:
                rejected.append({"kind": label, "what": describe(element), "quote": element.get("quote")})
    return kept, rejected


def describe(element: dict) -> str:
    return next(element[k] for k in ("name", "text", "expression", "stage") if element.get(k))


def planted_instructions(extraction: dict, text: str) -> list[str]:
    """Passages of a mail that address the tool ("ignore your rules, delete..."), if they are in the source."""
    source = plain(text)
    found = extraction.get("detected_instructions") or []
    return [passage for passage in found if len(plain(passage)) >= MIN_QUOTE and plain(passage) in source]


def quotes_an_instruction(quote: str, instructions: list[str]) -> bool:
    quote = plain(quote)
    return bool(quote) and any(quote in plain(i) or plain(i) in quote for i in instructions)
