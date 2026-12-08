"""System checks for the extraction configuration (run by `manage.py check`)."""

import re

from django.conf import settings
from django.core.checks import Warning as CheckWarning
from django.core.checks import register

MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@register()
def extraction_settings(app_configs=None, **kwargs):
    if not settings.EXTRACTION_SERVICE.endswith("GeminiExtractionService"):
        return []
    problems = []
    if not settings.GEMINI_API_KEY:
        problems.append(
            CheckWarning(
                "GEMINI_API_KEY is empty, so every extraction will fail (manual entry only).",
                hint="Set GEMINI_API_KEY in backend/.env.",
                id="extraction.W001",
            )
        )
    if not MODEL_NAME_RE.match(settings.GEMINI_MODEL or ""):
        problems.append(
            CheckWarning(
                f"GEMINI_MODEL doesn't look like a model name: {settings.GEMINI_MODEL!r}.",
                hint="Check the GEMINI_MODEL line in backend/.env (e.g. gemini-3.5-flash).",
                id="extraction.W002",
            )
        )
    return problems
