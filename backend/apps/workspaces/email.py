"""Outgoing email: one thin helper over Django's mail backend.

send_email() never raises: a failed email must not break the operation that triggered it.
It reports what really happened, so callers never claim "sent" when nothing left the
machine:
    {"sent": True,  "method": "smtp"}                                   delivered to the server
    {"sent": False, "method": "console", "reason": "no_email_configured"}  printed, not sent
    {"sent": False, "method": "smtp",    "reason": "send_failed"}        server/send error
("smtp" means any real backend; tests use Django's locmem backend.)

Emails never contain passwords, session tokens or internal ids; the only tokens are signed
share links, and those are left out entirely while FRONTEND_URL is a localhost address.
"""

from __future__ import annotations

import logging
import re
from email.utils import formataddr
from urllib.parse import urlsplit

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils.html import strip_tags

logger = logging.getLogger(__name__)

LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}

# (filename, content bytes, MIME type)
Attachment = tuple[str, bytes, str]


def is_console_backend() -> bool:
    return "console" in settings.EMAIL_BACKEND.lower()


def email_configured() -> bool:
    """True when emails would really be sent (not just printed to the terminal)."""
    if is_console_backend():
        return False
    if settings.EMAIL_BACKEND.endswith("smtp.EmailBackend"):
        return bool(settings.EMAIL_HOST_USER)
    return True  # e.g. locmem in tests, or a custom backend


def public_url(path: str) -> str | None:
    """FRONTEND_URL + path, or None while FRONTEND_URL is a localhost address (a link a
    client can't open is worse than no link)."""
    base = settings.FRONTEND_URL.rstrip("/")
    host = (urlsplit(base).hostname or "").lower()
    if not host or host in LOCAL_HOSTS or host.endswith(".localhost"):
        return None
    return f"{base}{path}"


def get_portal_url(token: str) -> str | None:
    """The public invoice-portal link for a share token, or None on localhost."""
    return public_url(f"/invoice-portal/{token}")


def clean_subject(subject: str) -> str:
    """One line (header injection is impossible), at most 200 chars."""
    return re.sub(r"\s+", " ", subject).strip()[:200]


def render_email(template: str, context: dict) -> tuple[str, str]:
    """(html, text) from email/{template}.html and email/{template}.txt."""
    html = render_to_string(f"email/{template}.html", context)
    text = render_to_string(f"email/{template}.txt", context)
    return html, text


def from_address() -> str:
    address = settings.DEFAULT_FROM_EMAIL or settings.EMAIL_HOST_USER or "noreply@localhost"
    return formataddr((settings.DEFAULT_FROM_NAME, address))


def send_email(
    to: str,
    subject: str,
    html_body: str,
    text_body: str = "",
    *,
    attachments: list[Attachment] | None = None,
    reply_to: str | None = None,
    headers: dict[str, str] | None = None,
) -> dict:
    """Send one email (see the module docstring for the result). Never raises."""
    console = is_console_backend()
    try:
        message = EmailMultiAlternatives(
            subject=clean_subject(subject),
            body=text_body or strip_tags(html_body),
            from_email=from_address(),
            to=[to],
            reply_to=[reply_to] if reply_to else None,
            headers=headers or None,
        )
        message.attach_alternative(html_body, "text/html")
        for filename, content, mimetype in attachments or []:
            message.attach(filename, content, mimetype)
        message.send(fail_silently=False)  # the console backend just prints it
    except Exception as exc:  # noqa: BLE001 — email failure must never break the caller
        logger.error("Email send failed to %s: %s: %s", to, type(exc).__name__, exc)
        if console:
            return {"sent": False, "method": "console", "reason": "no_email_configured"}
        return {"sent": False, "method": "smtp", "reason": "send_failed"}
    if console:
        return {"sent": False, "method": "console", "reason": "no_email_configured"}
    return {"sent": True, "method": "smtp"}


# --- API responses shared by the "send" endpoints -------------------------------------

NOT_CONFIGURED_DETAIL = (
    "No email server is configured. Set EMAIL_HOST_USER and EMAIL_HOST_PASSWORD in .env to "
    "send real emails, or use the 'Download & Email' button to send manually."
)


def not_configured_response(mailto: str):
    """503: only the console backend is set up, so nothing was sent (and nothing recorded).
    Carries a ready-made mailto: draft for the manual flow."""
    from rest_framework import status
    from rest_framework.response import Response

    return Response(
        {
            "error": {"message": NOT_CONFIGURED_DETAIL, "code": "email_not_configured"},
            "mailto_url": mailto,
        },
        status=status.HTTP_503_SERVICE_UNAVAILABLE,
    )


def send_failed_response():
    from rest_framework import status
    from rest_framework.response import Response

    return Response(
        {
            "error": {
                "message": "The email couldn't be sent. Please try again later.",
                "code": "email_send_failed",
            }
        },
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


def no_email_response(what: str = "this party"):
    from rest_framework import status
    from rest_framework.response import Response

    return Response(
        {
            "error": {
                "message": f"Add an email address to {what} first.",
                "code": "party_has_no_email",
            }
        },
        status=status.HTTP_422_UNPROCESSABLE_ENTITY,
    )
