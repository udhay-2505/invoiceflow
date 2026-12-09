"""Outgoing email (Phase 12): one thin helper over Django's mail backend.

send_email() never raises: a failed email must not break the operation that triggered it.
Callers decide what a failure means (e.g. the "send invoice" endpoint reports it).
Emails never contain passwords, session tokens or internal ids; the only tokens are the
signed share links in portal URLs and the one-time password-reset link.
"""

from __future__ import annotations

import logging
import re
from email.utils import formataddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import strip_tags

logger = logging.getLogger(__name__)


def clean_subject(subject: str) -> str:
    """One line (header injection is impossible), at most 200 chars."""
    return re.sub(r"\s+", " ", subject).strip()[:200]


def render_email(template: str, context: dict) -> tuple[str, str]:
    """(html, text) from email/{template}.html and email/{template}.txt."""
    html = render_to_string(f"email/{template}.html", context)
    text = render_to_string(f"email/{template}.txt", context)
    return html, text


def send_email(
    to: str,
    subject: str,
    html_body: str,
    text_body: str = "",
    *,
    reply_to: str | None = None,
    headers: dict[str, str] | None = None,
) -> bool:
    """Send one email. Returns True on success, False on any failure (logged, never raised)."""
    try:
        message = EmailMultiAlternatives(
            subject=clean_subject(subject),
            body=text_body or strip_tags(html_body),
            from_email=formataddr((settings.DEFAULT_FROM_NAME, settings.DEFAULT_FROM_EMAIL)),
            to=[to],
            reply_to=[reply_to] if reply_to else None,
            headers=headers or None,
        )
        message.attach_alternative(html_body, "text/html")
        message.send(fail_silently=False)
        return True
    except Exception as exc:  # noqa: BLE001 — email failure must never break the caller
        logger.error("Email send failed to %s: %s: %s", to, type(exc).__name__, exc)
        return False
