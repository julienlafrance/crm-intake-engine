"""What the engine knows about a source before any model reads it.

The identity of a source is stable (the recording id, the Message-ID, the hash of a note) and its version is the
hash of its content: the same webhook delivered twice, or replayed another day, is the same version. The people
met come from the source's own data (participants, sender, title), never from the model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from ..text import plain

MEETING_WORDS = (
    "visio",
    "dejeuner",
    "cafe",
    "appel",
    "call",
    "reunion",
    "rendez-vous",
    "rdv",
    "diner",
    "lunch",
)
_PUNCTUATION = " .,;:!?«»\"'"
_MIN_SEGMENT = 15  # characters: a shorter transcript line inside a quote locates nothing


@dataclass
class Source:
    identity: str
    origin: str  # call | note | mail
    title: str
    anchor: date  # day of the call, note or mail: relative dates count from it
    author: str
    text: str  # what the model reads, and where every quote must be found
    content_hash: str
    met: list[dict] = field(default_factory=list)  # people met: {"name", "email"}
    body_html: str = ""  # the note written in the CRM
    url: str | None = None
    segments: list[dict] = field(default_factory=list)  # transcript lines: {"seconds", "text"}
    sender: dict | None = None  # external sender of a mail: {"name", "email", "subject"}
    excluded_names: list[str] = field(default_factory=list)  # staff and service senders: never contacts
    excluded_emails: list[str] = field(default_factory=list)
    from_staff: bool = False  # a mail written by a member of the organisation

    @property
    def label(self) -> str:
        return f"{self.title} ({self.anchor.isoformat()})"

    @property
    def may_change_stage(self) -> bool:
        """An outsider's mail never moves a deal."""
        return self.origin != "mail" or self.from_staff


@dataclass(frozen=True)
class SourceLink:
    """Where a person can check a quote: the recording at the second it was said, or the mail."""

    url: str | None = None
    spoken_at: str | None = None


def source_link(source: Source, quote: str) -> SourceLink:
    if not source.url or source.origin != "call":
        return SourceLink(source.url)
    wanted = plain(quote).strip(_PUNCTUATION)
    for segment in source.segments:
        said = plain(segment["text"]).strip(_PUNCTUATION)
        if wanted and said and (wanted in said or (len(said) >= _MIN_SEGMENT and said in wanted)):
            separator = "&" if "?" in source.url else "?"
            return SourceLink(f"{source.url}{separator}t={segment['seconds']}", clock(segment["seconds"]))
    return SourceLink(source.url)


def clock(seconds: int) -> str:
    """134 -> "2:14"."""
    minutes, rest = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{rest:02d}" if hours else f"{minutes}:{rest:02d}"


def met_from_title(title: str) -> list[dict]:
    """The person named after a meeting word: "Déjeuner avec Ophélie Saulneret (Meridune)"."""
    words = title.split()
    if len(words) < 2 or plain(words[0]) not in MEETING_WORDS:
        return []
    name = re.sub(r"^(avec|with)\s+", "", " ".join(words[1:]), flags=re.I)
    name = re.sub(r"\s*[\(\[].*$", "", name)
    name = re.sub(r"\s+[-–—|:]\s+.*$", "", name)  # "- Zoom", "| second call"
    name = re.sub(r"(\s+(?:n°\s*|#)?\d+)+$", "", name).strip(" ,.;:")  # "3", "#2", "n° 2"
    return [{"name": name, "email": None}] if len(name.split()) >= 2 else []
