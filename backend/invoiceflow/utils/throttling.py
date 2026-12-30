"""Rate limiting (security audit #2) and the client IP it is keyed on (#10).

Rates live in settings.RATE_LIMITS ({scope: "N/period"}, period s/m/h/d), read at request
time so tests can override them. Counters are kept in Django's cache (per process).

A view opts in with `throttle_scope` (keyed per user when logged in, else per client IP)
and, for endpoints that name an account, `email_throttle_scope` (keyed per email in the
request body, so spreading attempts over many IPs doesn't help). Login counts only failed
attempts per email (FailureCounter), so a correct password always gets through.

Client IP: behind Railway's edge, the socket peer is a proxy. settings.CLIENT_IP_HEADER
names the request header the edge sets and overwrites (production: X-Real-IP, see
Railway's docs); locally it is unset and REMOTE_ADDR is used. Never X-Forwarded-For's
first entry, which the caller controls.
"""

from __future__ import annotations

import hashlib

from django.conf import settings
from django.core.cache import cache
from rest_framework.throttling import SimpleRateThrottle


def client_ip(request) -> str:
    """The caller's IP address, as described in the module docstring."""
    meta = getattr(request, "META", {})
    header = getattr(settings, "CLIENT_IP_HEADER", "")
    if header:
        value = (meta.get(header) or "").split(",")[0].strip()
        if value:
            return value[:64]
    return (meta.get("REMOTE_ADDR") or "")[:64]


def _rate(scope: str | None) -> str | None:
    return getattr(settings, "RATE_LIMITS", {}).get(scope) if scope else None


class ScopedThrottle(SimpleRateThrottle):
    """Limits a view by `view.<scope_attr>` (see the module docstring)."""

    scope_attr = "throttle_scope"
    cache_format = "throttle:%(scope)s:%(ident)s"

    def __init__(self):  # the rate is looked up per request, not at construction
        pass

    def allow_request(self, request, view) -> bool:
        self.scope = getattr(view, self.scope_attr, None)
        self.rate = _rate(self.scope)
        if self.rate is None:
            return True
        self.num_requests, self.duration = self.parse_rate(self.rate)
        return super().allow_request(request, view)

    def get_cache_key(self, request, view) -> str | None:
        ident = self.ident(request)
        if not ident:
            return None
        return self.cache_format % {"scope": self.scope, "ident": ident}

    def ident(self, request) -> str | None:
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            return f"user:{user.pk}"
        return f"ip:{client_ip(request)}"


def email_key(email) -> str | None:
    if not isinstance(email, str) or not email.strip():
        return None
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:32]


class EmailThrottle(ScopedThrottle):
    """Limits by the email address in the request body (`view.email_throttle_scope`)."""

    scope_attr = "email_throttle_scope"

    def ident(self, request) -> str | None:
        data = request.data if hasattr(request.data, "get") else {}
        key = email_key(data.get("email"))
        return f"email:{key}" if key else None


class FailureCounter:
    """Counts failures only (e.g. wrong passwords per account) within a rate window."""

    def __init__(self, scope: str, ident: str | None):
        rate = _rate(scope)
        self.limit, self.window = (
            SimpleRateThrottle.parse_rate(None, rate) if rate else (None, None)
        )
        self.key = f"failures:{scope}:{ident}" if ident and rate else None

    def blocked(self) -> bool:
        return self.key is not None and cache.get(self.key, 0) >= self.limit

    def record(self) -> None:
        if self.key is None:
            return
        if cache.add(self.key, 1, self.window):
            return
        try:
            cache.incr(self.key)
        except ValueError:  # expired between add and incr
            cache.set(self.key, 1, self.window)

    def reset(self) -> None:
        if self.key is not None:
            cache.delete(self.key)

    @property
    def wait(self) -> int:
        return self.window or 0
