"""A recorded call, from the JSON a recording tool posts to a webhook.

    {"recording_id": "...", "title": "...", "started_at": "2026-11-18T09:00:00Z", "url": "https://...",
     "recorded_by": "...", "summary": "...",
     "participants": [{"name": "...", "email": "...", "external": true}],
     "transcript": [{"speaker": "...", "at": "00:02:14", "text": "..."}]}

The model reads the whole transcript with its speakers. The tool's own summary paraphrases, so a quote could not
be checked against it: it is read only when there is no transcript.
"""

from __future__ import annotations

import html
from datetime import datetime

from ..config import TIMEZONE, is_staff_address
from ..text import content_hash
from .model import Source, met_from_title
from .note import bullets_html


def from_call(payload: dict) -> Source:
    title = payload.get("title") or "Call"
    author = payload.get("recorded_by") or ""
    summary = payload.get("summary") or ""
    transcript = payload.get("transcript") or []
    participants = payload.get("participants") or []
    started = datetime.fromisoformat(payload["started_at"].replace("Z", "+00:00"))
    anchor = started.astimezone(TIMEZONE).date()

    # A colleague is internal whatever the recording tool says: its "external" compares with the recorder.
    staff = [p for p in participants if is_staff_address(p.get("email"))]
    guests = [p for p in participants if p.get("external") and p not in staff]
    met = [{"name": p.get("name"), "email": (p.get("email") or "").lower() or None} for p in guests]

    header = [f"Call: {title}", f"Date: {anchor.isoformat()}"]
    if author:
        header.append(f"Recorded by: {author}")
    if participants:
        header += ["Participants:", *(_participant_line(p, p in guests) for p in participants)]
    if transcript:
        said = [f"{line['speaker']}: {line['text']}" if line.get("speaker") else line["text"] for line in transcript]
        read, version = ["Transcript:", *said], "\n".join(line["text"] for line in transcript)
    else:
        read, version = ["Summary:", summary], summary

    body = f"<p><b>{html.escape(author)}</b>, recorded call</p>" if author else ""
    body += bullets_html(summary)
    if payload.get("url"):
        body += f'<p><a href="{html.escape(payload["url"])}">Recording</a></p>'
    return Source(
        identity=f"call:{payload['recording_id']}",
        origin="call",
        title=title,
        anchor=anchor,
        author=author,
        text="\n".join(header + read),
        content_hash=content_hash(version),
        met=met or met_from_title(title),
        body_html=body,
        url=payload.get("url"),
        segments=[
            {"seconds": seconds, "text": line["text"]}
            for line in transcript
            if (seconds := _seconds(line.get("at"))) is not None
        ],
        excluded_names=[p["name"] for p in staff if p.get("name")],
        excluded_emails=[p["email"].lower() for p in staff],
    )


def _participant_line(participant: dict, external: bool) -> str:
    """A colleague's address is never given to the model."""
    name = participant.get("name") or "participant"
    address = f" ({participant['email']})" if external and participant.get("email") else ""
    return f"- {name}{address}, {'external' if external else 'internal'}"


def _seconds(stamp: str | None) -> int | None:
    """ "00:02:14" -> 134."""
    parts = (stamp or "").split(":")
    if not all(part.strip().isdigit() for part in parts):
        return None
    total = 0
    for part in parts:
        total = total * 60 + int(part)
    return total
