"""A note typed by hand."""

from __future__ import annotations

import html
import re
from datetime import date

from ..text import content_hash
from .model import Source, met_from_title

_FRONT_MATTER = re.compile(r"---\n(.*?)\n---\n\n(.*)", re.S)


def from_note(text: str, anchor: date | str, author: str, title: str) -> Source:
    """A typed note has no id: its identity is its content, so an edited note is a new source."""
    anchor = date.fromisoformat(anchor) if isinstance(anchor, str) else anchor
    text = text.strip()
    digest = content_hash(f"{title}\n{text}")
    return Source(
        identity=f"note:{digest[:40]}",
        origin="note",
        title=title,
        anchor=anchor,
        author=author,
        text=f"{title}\n{text}",
        content_hash=digest,
        met=met_from_title(title),
        body_html=f"<p><b>{html.escape(author)}</b>, {anchor.isoformat()}</p>" + bullets_html(text),
    )


def from_note_file(content: str) -> Source:
    """A note file: front matter (date, author, title), a blank line, the text."""
    found = _FRONT_MATTER.fullmatch(content)
    if not found:
        raise ValueError("note file: expected a '---' front matter with date, author and title")
    front = dict(line.split(": ", 1) for line in found[1].splitlines())
    return from_note(found[2], front["date"], front.get("author", ""), front["title"])


def bullets_html(markdown: str) -> str:
    """Bullets and paragraphs as HTML; the text itself is escaped, never interpreted."""
    out: list[str] = []
    items: list[str] = []

    def close_list() -> None:
        if items:
            out.append("<ul>" + "".join(items) + "</ul>")
            items.clear()

    for line in filter(None, map(str.strip, markdown.splitlines())):
        if line.startswith(("- ", "* ")):
            items.append(f"<li>{html.escape(line[2:])}</li>")
        else:
            close_list()
            out.append(f"<p>{html.escape(line)}</p>")
    close_list()
    return "".join(out)
