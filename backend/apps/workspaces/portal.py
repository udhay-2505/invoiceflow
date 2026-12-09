"""Signed, expiring share links for public portal pages (estimates, invoices).

A token is TimestampSigner(salt).sign("<object id>.<random nonce>"): the nonce makes every
issued link different, so issuing a new one replaces the old (the object stores its current
token and the portal accepts only that). Links last 30 days.
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from django.core import signing

MAX_AGE = timedelta(days=30)
# When (re)sending, reuse the current link only if it has at least this long left.
MIN_REMAINING = timedelta(days=7)


class InvalidToken(Exception):
    pass


def make_token(salt: str, object_id) -> str:
    return signing.TimestampSigner(salt=salt).sign(f"{object_id}.{secrets.token_urlsafe(9)}")


def object_id_for(salt: str, token: str, max_age: timedelta = MAX_AGE) -> str:
    """The object id inside a valid, unexpired token; InvalidToken otherwise."""
    try:
        value = signing.TimestampSigner(salt=salt).unsign(token, max_age=max_age)
    except signing.BadSignature as exc:  # includes SignatureExpired
        raise InvalidToken() from exc
    return value.split(".", 1)[0]


def fresh_token(salt: str, current: str, object_id) -> str:
    """`current` if it's valid for at least MIN_REMAINING more, else a new token."""
    if current:
        try:
            if object_id_for(salt, current, MAX_AGE - MIN_REMAINING) == str(object_id):
                return current
        except InvalidToken:
            pass
    return make_token(salt, object_id)
