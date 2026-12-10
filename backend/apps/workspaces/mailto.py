"""Pre-filled mailto: links for the "Download & Email" flow (no email server needed).

mailto: can carry the recipient, subject and a PLAIN-TEXT body only: no HTML and no
attachments (the user attaches the downloaded PDF). The body never contains portal links
(on a local install they'd point to localhost) and is kept under MAX_BODY characters so
the whole URL stays within what mail apps reliably accept (~2,000 characters).
"""

from __future__ import annotations

from urllib.parse import quote

from apps.workspaces.models import Workspace

MAX_BODY = 1500
MAX_NOTES = 200


def truncate(text: str, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def sign_off(workspace: Workspace) -> list[str]:
    lines = ["Thank you,", workspace.legal_name or workspace.name]
    contact = " · ".join(v for v in (workspace.phone, workspace.email) if v)
    if contact:
        lines.append(contact)
    return lines


def compose_body(
    head: list[str], details: list[tuple[str, str]], notes: str, tail: list[str]
) -> str:
    """Join the parts; shorten the notes (then drop them) if the body would be too long."""
    for notes_limit in (MAX_NOTES, 80, 0):
        parts = [*head, ""]
        parts += [f"{label}: {value}" for label, value in details]
        note = truncate(notes, notes_limit) if notes_limit else ""
        if note:
            parts += ["", note]
        parts += ["", *tail]
        body = "\n".join(parts)
        if len(body) <= MAX_BODY:
            return body
    return body[:MAX_BODY]


def mailto_url(to: str, subject: str, body: str) -> str:
    """RFC 6068: everything percent-encoded, line breaks as %0D%0A."""
    return (
        f"mailto:{quote(to, safe='@')}"
        f"?subject={quote(subject, safe='')}"
        f"&body={quote(body.replace(chr(10), chr(13) + chr(10)), safe='')}"
    )
