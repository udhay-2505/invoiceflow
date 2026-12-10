"""Pre-filled mailto: links for the "Download & Email" flow (no email server needed).

mailto: can carry the recipient, subject and a PLAIN-TEXT body only: no HTML and no
attachments (the user attaches the downloaded PDF). The body never contains portal links
(on a local install they'd point to localhost). The body is kept under MAX_BODY characters
and, if the encoded URL would still exceed MAX_URL (non-ASCII such as "₹" triples when
percent-encoded), the body is trimmed further, so it stays well within what browsers and
mail apps reliably accept (~2,000 characters).
"""

from __future__ import annotations

import logging
from urllib.parse import quote

from apps.workspaces.models import Workspace

MAX_BODY = 1000
MAX_URL = 1500
MAX_NOTES = 200

logger = logging.getLogger(__name__)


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


def _encode(to: str, subject: str, body: str) -> str:
    """RFC 6068: everything percent-encoded, line breaks as %0D%0A."""
    return (
        f"mailto:{quote(to, safe='@')}"
        f"?subject={quote(subject, safe='')}"
        f"&body={quote(body.replace(chr(10), chr(13) + chr(10)), safe='')}"
    )


def mailto_url(to: str, subject: str, body: str) -> str:
    """The mailto: URL, trimming the body (from the end) until it fits in MAX_URL."""
    body = body[:MAX_BODY]
    url = _encode(to, subject, body)
    original = len(url)
    while len(url) > MAX_URL and body:
        body = body[: max(0, len(body) - max(20, len(body) // 10))].rstrip()
        url = _encode(to, subject, body + ("\n…" if body else ""))
    if len(url) != original:
        logger.warning("mailto URL trimmed from %d to %d characters", original, len(url))
    else:
        logger.info("mailto URL length: %d characters", len(url))
    return url
