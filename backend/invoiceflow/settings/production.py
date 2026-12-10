"""Production overrides. Secure-by-default; anything environment-specific still comes from env."""

from .base import *  # noqa: F403

DEBUG = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
# Email is configured from .env in settings/base.py (EMAIL_HOST, EMAIL_HOST_USER, …), the same
# in every environment. For SendGrid: EMAIL_HOST=smtp.sendgrid.net, EMAIL_HOST_USER=apikey,
# EMAIL_HOST_PASSWORD=<your SendGrid API key>.
