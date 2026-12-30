"""Text comparison shared by the engine: a quote with its source, a name with a record."""

from __future__ import annotations

import re
import unicodedata
from hashlib import sha256

_WORD = re.compile(r"[a-z0-9]+")


def plain(text: str | None) -> str:
    """Lowercase, no accents, straight apostrophes, single spaces."""
    text = unicodedata.normalize("NFKD", (text or "").replace("\u2019", "'").replace("\u00a0", " "))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).casefold().split())


def words(text: str | None) -> str:
    """The letters and digits of a text, one space between words: punctuation never hides a name."""
    return " ".join(_WORD.findall(plain(text)))


def content_hash(text: str) -> str:
    """Hash of a content, blind to white space and Unicode form: reformatting is not a new version."""
    return sha256(" ".join(unicodedata.normalize("NFC", text or "").split()).encode()).hexdigest()


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"
