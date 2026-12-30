"""Shared settings. Every environment-specific value is read from the environment."""

from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # backend/

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, []),
    SESSION_COOKIE_SECURE=(bool, True),
    UPLOAD_DIR=(str, "uploads/"),
    MAX_UPLOAD_SIZE_BYTES=(int, 10 * 1024 * 1024),
    EXTRACTION_TIMEOUT_SECONDS=(int, 30),
    GEMINI_API_KEY=(str, ""),
    GEMINI_MODEL=(str, "gemini-3.5-flash"),
    PASSWORD_RESET_TIMEOUT=(int, 60 * 60),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "rest_framework",
    "social_django",
    # project apps are added here phase by phase
    "apps.workspaces",
    "apps.auth_ext",
    "apps.parties",
    "apps.items",
    "apps.invoices",
    "apps.estimates",
    "apps.documents",
    "apps.extraction",
    "apps.payments",
    "apps.expenses",
    "apps.dashboard",
    "apps.export",
    "apps.reports",
    "apps.alerts",
    "apps.goals",
    "apps.ai_consultant",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "invoiceflow.utils.security_headers.ContentSecurityPolicyMiddleware",
]

# Content-Security-Policy (invoiceflow/utils/security_headers.py; frame-ancestors is added
# there). Third parties: Google Fonts, Google Identity Services (sign-in button), Razorpay
# Checkout. Styles allow 'unsafe-inline' because Google's and Razorpay's widgets inject
# <style>; scripts never do.
CONTENT_SECURITY_POLICY = {
    "default-src": "'self'",
    "script-src": "'self' https://accounts.google.com/gsi/client https://checkout.razorpay.com",
    "style-src": (
        "'self' 'unsafe-inline' https://fonts.googleapis.com https://accounts.google.com/gsi/style"
    ),
    "font-src": "'self' data: https://fonts.gstatic.com",
    "img-src": "'self' data: blob: https:",
    "connect-src": (
        "'self' https://accounts.google.com/gsi/ https://api.razorpay.com "
        "https://lumberjack.razorpay.com"
    ),
    "frame-src": (
        "'self' blob: https://accounts.google.com https://api.razorpay.com "
        "https://checkout.razorpay.com"
    ),
    "object-src": "'none'",
    "base-uri": "'self'",
    "form-action": "'self' https://api.razorpay.com",
}

ROOT_URLCONF = "invoiceflow.urls"
WSGI_APPLICATION = "invoiceflow.wsgi.application"

DATABASES = {"default": env.db("DATABASE_URL")}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Auth: email login, UUID primary key (apps/auth_ext/models.py)
AUTH_USER_MODEL = "auth_ext.User"
AUTHENTICATION_BACKENDS = [
    "social_core.backends.google.GoogleOAuth2",
    "django.contrib.auth.backends.ModelBackend",
]

# Google sign-in (apps/auth_ext/google_views.py). Empty client ID = Google sign-in is off.
SOCIAL_AUTH_GOOGLE_OAUTH2_KEY = env("GOOGLE_CLIENT_ID", default="")
SOCIAL_AUTH_GOOGLE_OAUTH2_SECRET = env("GOOGLE_CLIENT_SECRET", default="")
SOCIAL_AUTH_GOOGLE_OAUTH2_SCOPE = ["email", "profile"]
# The Google sign-in popup talks back to this page; "same-origin" (Django's default) blocks it.
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin-allow-popups"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_RESET_TIMEOUT = env("PASSWORD_RESET_TIMEOUT")  # seconds
# Base of links we hand out (password reset, portal links in emails). Portal links are left
# out of emails while this is a localhost address (clients couldn't open them).
FRONTEND_URL = env(
    "FRONTEND_URL", default=env("ALLOWED_ORIGIN", default="http://localhost:5173")
).rstrip("/")

# Email is sent through the Resend HTTP API (apps/workspaces/email.py send_email). Without
# RESEND_API_KEY nothing is sent: emails are printed to the terminal and "Send Invoice" says
# so. DEFAULT_FROM_EMAIL must use a domain verified in Resend.
RESEND_API_KEY = env("RESEND_API_KEY", default="")
# EMAIL_BACKEND only prints emails to the terminal when there is no key (Django's console
# backend, made Windows-safe: Django's own fails on "₹" in cp1252 consoles).
EMAIL_BACKEND = env("EMAIL_BACKEND", default="services.email_backends.ConsoleEmailBackend")
# May include a display name ("InvoiceBook <billing@yourdomain.com>"); without one,
# DEFAULT_FROM_NAME is used (apps/workspaces/email.py from_address()).
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="InvoiceBook <noreply@example.com>")
DEFAULT_FROM_NAME = env("DEFAULT_FROM_NAME", default="InvoiceBook")
EMAIL_TIMEOUT = 15  # seconds; sending happens inside the request

# Templates: only used for emails (apps/*/templates/email/); autoescaping stays on.
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    }
]

# Sessions & CSRF
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = env("SESSION_COOKIE_SECURE")
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_TRUSTED_ORIGINS = [env("ALLOWED_ORIGIN")]
CSRF_FAILURE_VIEW = "invoiceflow.views.csrf_failure"

# I18n / time. Stored datetimes are UTC; "today" for business logic is computed
# in the workspace timezone via utils.dates.today_in_tz.
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    # Phase 15: every authenticated endpoint is also role-checked (members are read-only).
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
        "apps.workspaces.permissions.WorkspaceRolePermission",
    ],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "EXCEPTION_HANDLER": "invoiceflow.utils.exceptions.custom_exception_handler",
    # Opt-in per view (throttle_scope); rates are RATE_LIMITS below.
    "DEFAULT_THROTTLE_CLASSES": ["invoiceflow.utils.throttling.ScopedThrottle"],
}

# Rate limits (invoiceflow/utils/throttling.py): scope -> "requests/period" (s, m, h, d).
# Keyed per client IP when anonymous, per user when logged in; *_email per address.
RATE_LIMITS = {
    "public": "120/m",  # baseline for every anonymous endpoint (PublicAPIView)
    "login": "30/m",
    "login_failures": "10/h",  # wrong passwords per account
    "register": "10/h",
    "google": "30/m",
    "password_reset": "10/h",
    "password_reset_email": "3/h",
    "password_reset_confirm": "20/h",
    "verify_email": "30/h",
    "verify_email_resend": "3/h",
    "password_change": "10/h",
    "invite_accept": "30/h",
    "portal": "120/m",
    "portal_pdf": "30/m",
    "portal_payment": "30/h",
    "portal_action": "20/h",
}
# The request header carrying the real client IP behind a proxy, as a META key (e.g.
# HTTP_X_REAL_IP). Empty: use REMOTE_ADDR (no proxy). Production sets it.
CLIENT_IP_HEADER = env("CLIENT_IP_HEADER", default="")

# File storage
_upload_dir = Path(env("UPLOAD_DIR"))
UPLOAD_DIR = _upload_dir if _upload_dir.is_absolute() else BASE_DIR / _upload_dir
MAX_UPLOAD_SIZE_BYTES = env("MAX_UPLOAD_SIZE_BYTES")
STORAGE_BACKEND = "services.storage.LocalStorageBackend"

# AI extraction
EXTRACTION_SERVICE = "services.extraction.GeminiExtractionService"
EXTRACTION_TIMEOUT_SECONDS = env("EXTRACTION_TIMEOUT_SECONDS")
GEMINI_API_KEY = env("GEMINI_API_KEY")
GEMINI_MODEL = env("GEMINI_MODEL")

# Phase 17E: AI Business Consultant (Gemini, same key and model as extraction).
AI_CONSULTANT_ENABLED = env.bool("AI_CONSULTANT_ENABLED", default=True)
AI_CONSULTANT_TIMEOUT_SECONDS = env.int("AI_CONSULTANT_TIMEOUT_SECONDS", default=30)
AI_CONSULTANT_RATE_LIMIT_PER_HOUR = 20

# Online payments (Phase 14). Off unless RAZORPAY_ENABLED=true AND both API keys are set.
# The key secret and webhook secret never leave the server; only the key id (public) does.
RAZORPAY_ENABLED = env.bool("RAZORPAY_ENABLED", default=False)
RAZORPAY_KEY_ID = env("RAZORPAY_KEY_ID", default="")
RAZORPAY_KEY_SECRET = env("RAZORPAY_KEY_SECRET", default="")
RAZORPAY_WEBHOOK_SECRET = env("RAZORPAY_WEBHOOK_SECRET", default="")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
