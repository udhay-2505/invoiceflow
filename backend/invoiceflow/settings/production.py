"""Production overrides. Secure-by-default; anything environment-specific still comes from env."""

from invoiceflow.utils.security_headers import whitenoise_headers

from .base import *  # noqa: F403
from .base import BASE_DIR, INSTALLED_APPS, MIDDLEWARE, env

DEBUG = False
SECRET_KEY = env("SECRET_KEY")
# "*.example.com" isn't Django syntax (it never matched anything), so it's dropped rather
# than silently ignored; use ".example.com" for a domain and its subdomains.
ALLOWED_HOSTS = [h for h in env.list("ALLOWED_HOSTS", default=[]) if not h.startswith("*.")]
# Railway's deploy health check sends this Host header (it only reaches the service from inside
# Railway's network).
ALLOWED_HOSTS.append("healthcheck.railway.app")
DATABASES = {"default": env.db("DATABASE_URL")}

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
# Railway's edge terminates TLS and sets (overwrites) X-Forwarded-Proto and X-Real-IP.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)  # 1 year
CLIENT_IP_HEADER = env("CLIENT_IP_HEADER", default="HTTP_X_REAL_IP")
# The edge already redirects http -> https; no SECURE_SSL_REDIRECT, so Railway's internal
# health check (plain http, no proxy headers) still gets a 200.
# Email goes through Resend (settings/base.py): set RESEND_API_KEY and DEFAULT_FROM_EMAIL.

# Static files, served by WhiteNoise from STATIC_ROOT after `collectstatic`.
INSTALLED_APPS = [*INSTALLED_APPS, "django.contrib.staticfiles"]
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# The React build (copied here by the Railway build command) is served from the site root.
WHITENOISE_ROOT = BASE_DIR / "frontend_dist"
WHITENOISE_INDEX_FILE = True
# "/" (index.html) is served by WhiteNoise, not Django: give it the same frame/CSP headers.
WHITENOISE_ADD_HEADERS_FUNCTION = whitenoise_headers
_security = MIDDLEWARE.index("django.middleware.security.SecurityMiddleware")
MIDDLEWARE = [
    *MIDDLEWARE[: _security + 1],
    "whitenoise.middleware.WhiteNoiseMiddleware",
    *MIDDLEWARE[_security + 1 :],
]
# Django 5.1+ replaced STATICFILES_STORAGE with STORAGES (the old setting is ignored).
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
