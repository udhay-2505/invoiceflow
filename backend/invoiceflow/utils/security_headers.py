"""Content-Security-Policy and frame protection (security audit #7, #11).

Django responses get the policy from ContentSecurityPolicyMiddleware. Files WhiteNoise
serves itself (the React index at "/", and assets) never reach Django's middleware, so
whitenoise_headers() adds the same headers there (settings.WHITENOISE_ADD_HEADERS_FUNCTION).

frame-ancestors 'none' (like X-Frame-Options: DENY) everywhere, except responses that
opt in to same-origin framing with X-Frame-Options: SAMEORIGIN (the in-app PDF preview).
"""

from __future__ import annotations

from django.conf import settings


def policy(frame_ancestors: str = "'none'") -> str:
    directives = dict(settings.CONTENT_SECURITY_POLICY)
    directives["frame-ancestors"] = frame_ancestors
    return "; ".join(f"{name} {value}".strip() for name, value in directives.items())


class ContentSecurityPolicyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if "Content-Security-Policy" not in response:
            same_origin = response.get("X-Frame-Options", "").upper() == "SAMEORIGIN"
            response["Content-Security-Policy"] = policy("'self'" if same_origin else "'none'")
        return response


def whitenoise_headers(headers, path: str, url: str) -> None:
    """WHITENOISE_ADD_HEADERS_FUNCTION: frame protection and CSP for static files too."""
    headers["X-Frame-Options"] = "DENY"
    headers["Content-Security-Policy"] = policy()
    headers["X-Content-Type-Options"] = "nosniff"
