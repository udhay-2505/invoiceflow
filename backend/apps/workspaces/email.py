"""Outgoing email: one thin helper, sending through the Resend HTTP API.

send_email() never raises: a failed email must not break the operation that triggered it.
It reports what really happened, so callers never claim "sent" when nothing left the
machine:
    {"sent": True,  "method": "resend"}                                 accepted by Resend
    {"sent": False, "method": "console", "reason": "no_email_configured"}  printed, not sent
    {"sent": False, "method": "resend",  "reason": "send_failed"}       API/network error
Without RESEND_API_KEY every email is printed to the terminal (EMAIL_BACKEND's console
backend) and nothing is sent; there is no SMTP path.

Emails never contain passwords, session tokens or internal ids; the only tokens are signed
share links, and those are left out entirely while FRONTEND_URL is a localhost address.
"""

from __future__ import annotations

import base64
import logging
import re
from email.utils import formataddr, parseaddr
from urllib.parse import urlsplit

import resend
from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.template.loader import render_to_string
from django.utils.html import strip_tags

logger = logging.getLogger(__name__)

LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}

# (filename, content bytes, MIME type)
Attachment = tuple[str, bytes, str]


def email_configured() -> bool:
    """True when emails are really sent: a Resend API key is set."""
    return bool(settings.RESEND_API_KEY)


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
    """DEFAULT_FROM_EMAIL as given when it has a display name; otherwise named
    DEFAULT_FROM_NAME (wrapping a named address again would give a broken From header)."""
    configured = (settings.DEFAULT_FROM_EMAIL or "").strip()
    name, address = parseaddr(configured)
    address = address or "noreply@localhost"
    return formataddr((name or settings.DEFAULT_FROM_NAME, address))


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
    subject = clean_subject(subject)
    text_body = text_body or strip_tags(html_body)
    if not email_configured():
        print_email(to, subject, html_body, text_body, attachments, reply_to, headers)
        return {"sent": False, "method": "console", "reason": "no_email_configured"}

    params: dict = {
        "from": from_address(),
        "to": [to],
        "subject": subject,
        "html": html_body,
        "text": text_body,
    }
    if reply_to:
        params["reply_to"] = [reply_to]
    if headers:
        params["headers"] = headers
    if attachments:
        params["attachments"] = [
            {
                "filename": filename,
                "content": base64.b64encode(content).decode("ascii"),
                "content_type": mimetype,
            }
            for filename, content, mimetype in attachments
        ]
    try:
        resend.api_key = settings.RESEND_API_KEY
        resend.Emails.send(params)
    except Exception as exc:  # noqa: BLE001 — email failure must never break the caller
        logger.error("Email send failed to %s: %s: %s", to, type(exc).__name__, exc)
        return {"sent": False, "method": "resend", "reason": "send_failed"}
    return {"sent": True, "method": "resend"}


def print_email(to, subject, html_body, text_body, attachments, reply_to, headers) -> None:
    """No Resend key: print the email to the terminal instead of sending it."""
    try:
        message = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=from_address(),
            to=[to],
            reply_to=[reply_to] if reply_to else None,
            headers=headers or None,
            connection=get_connection(settings.EMAIL_BACKEND),
        )
        message.attach_alternative(html_body, "text/html")
        for filename, content, mimetype in attachments or []:
            message.attach(filename, content, mimetype)
        message.send(fail_silently=False)
    except Exception as exc:  # noqa: BLE001 — printing is best effort
        logger.warning("Couldn't print email to %s: %s", to, exc)


# --- API responses shared by the "send" endpoints -------------------------------------

NOT_CONFIGURED_DETAIL = (
    "Email sending isn't set up: emails are only printed in the server log. Set "
    "RESEND_API_KEY to send real emails, or download the PDF and send it manually."
)


def not_configured_response():
    """503: no Resend key, so nothing was sent (and nothing recorded)."""
    from rest_framework import status
    from rest_framework.response import Response

    return Response(
        {
            "error": {"message": NOT_CONFIGURED_DETAIL, "code": "email_not_configured"},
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
