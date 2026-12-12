"""Production overrides. Secure-by-default; anything environment-specific still comes from env."""

from .base import *  # noqa: F403
from .base import BASE_DIR, INSTALLED_APPS, MIDDLEWARE, env

DEBUG = False
SECRET_KEY = env("SECRET_KEY")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[])
DATABASES = {"default": env.db("DATABASE_URL")}

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
# Email is configured from .env in settings/base.py (EMAIL_HOST, EMAIL_HOST_USER, …), the same
# in every environment. For SendGrid: EMAIL_HOST=smtp.sendgrid.net, EMAIL_HOST_USER=apikey,
# EMAIL_HOST_PASSWORD=<your SendGrid API key>.

# Static files, served by WhiteNoise from STATIC_ROOT after `collectstatic`.
INSTALLED_APPS = [*INSTALLED_APPS, "django.contrib.staticfiles"]
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# The React build (copied here by the Railway build command) is served from the site root.
WHITENOISE_ROOT = BASE_DIR / "frontend_dist"
WHITENOISE_INDEX_FILE = True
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
