"""Sources to process: a recorded call, a typed note, a mail. Each reader is deterministic."""

from .call import from_call
from .mail import from_mail, ignored_reason
from .model import Source, SourceLink, source_link
from .note import from_note, from_note_file

__all__ = [
    "Source",
    "SourceLink",
    "from_call",
    "from_mail",
    "from_note",
    "from_note_file",
    "ignored_reason",
    "source_link",
]
