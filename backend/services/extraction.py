"""AI extraction behind a swappable interface (ARCHITECTURE.md section 9).

GeminiExtractionService sends the raw document bytes (PDF or image) to Gemini and
parses a fixed JSON schema back. Any failure returns status 'failed' so the user
always falls back to manual entry; extraction never blocks them.
"""

from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from django.conf import settings
from django.utils.module_loading import import_string
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

logger = logging.getLogger(__name__)

Confidence = Literal["high", "medium", "low"]
ExtractionStatus = Literal["success", "partial", "failed"]

EXTRACTION_FIELDS: tuple[str, ...] = (
    "party_name",
    "party_gstin",
    "party_address",
    "invoice_number",
    "invoice_date",
    "due_date",
    "subtotal",
    "discount",
    "tax_amount",
    "total",
    "currency",
)


@dataclass(frozen=True)
class FieldValue:
    value: str | None
    confidence: Confidence


# Why an extraction failed: stored on ExtractionRecord.error_code and shown to the user.
# Never the raw API error (it can echo request details).
ERROR_MESSAGES: dict[str, str] = {
    "not_configured": "AI extraction isn't set up on this server (no Gemini API key).",
    "auth_failed": "The AI service rejected the server's API key. Ask your administrator.",
    "quota_exceeded": "The AI service's usage limit has been reached. Try again later.",
    "timeout": "The AI service took too long to respond. Try Re-extract.",
    "service_unavailable": "The AI service is temporarily unavailable. Try Re-extract shortly.",
    "unreadable_file": (
        "The AI service couldn't read this file. It may be damaged, password-protected "
        "or not a supported PDF/image."
    ),
    "invalid_response": "The AI service returned an answer that couldn't be read. Try Re-extract.",
    "no_invoice_data": "No invoice details were found in this document. Is it an invoice?",
    "unknown": "Extraction failed unexpectedly. Try Re-extract.",
}


def error_message(code: str | None) -> str | None:
    return ERROR_MESSAGES.get(code or "", ERROR_MESSAGES["unknown"]) if code else None


@dataclass(frozen=True)
class ExtractionResult:
    status: ExtractionStatus
    fields: dict[str, FieldValue] = field(default_factory=dict)
    raw_response: dict | None = None  # stored in ExtractionRecord for audit
    error_code: str | None = None  # a key of ERROR_MESSAGES when status is "failed"

    @classmethod
    def failed(cls, error_code: str = "unknown") -> ExtractionResult:
        """All fields null, so the user falls back to a manual form."""
        return cls(
            status="failed",
            fields={name: FieldValue(value=None, confidence="low") for name in EXTRACTION_FIELDS},
            raw_response=None,
            error_code=error_code,
        )


class ExtractionService:
    #: Recorded on ExtractionRecord.model_used.
    model_name: str = "unknown"

    def extract(self, file_path: str, mime_type: str) -> ExtractionResult:
        raise NotImplementedError


class StubExtractionService(ExtractionService):
    """Always fails, which exercises the manual-entry fallback (tests, or no API key)."""

    model_name = "stub"

    def extract(self, file_path: str, mime_type: str) -> ExtractionResult:
        return ExtractionResult.failed("not_configured")


# --- Gemini --------------------------------------------------------------------------

EXTRACTION_PROMPT = """
Extract invoice data from this document. Return ONLY valid JSON — no markdown, no code fences, no explanation.

Use this exact schema:
{
  "party_name": {"value": "string or null", "confidence": "high|medium|low"},
  "party_gstin": {"value": "string or null", "confidence": "high|medium|low"},
  "party_address": {"value": "string or null", "confidence": "high|medium|low"},
  "invoice_number": {"value": "string or null", "confidence": "high|medium|low"},
  "invoice_date": {"value": "YYYY-MM-DD or null", "confidence": "high|medium|low"},
  "due_date": {"value": "YYYY-MM-DD or null", "confidence": "high|medium|low"},
  "subtotal": {"value": "decimal string or null", "confidence": "high|medium|low"},
  "discount": {"value": "decimal string or null", "confidence": "high|medium|low"},
  "tax_amount": {"value": "decimal string or null", "confidence": "high|medium|low"},
  "total": {"value": "decimal string or null", "confidence": "high|medium|low"},
  "currency": {"value": "3-letter ISO code or null", "confidence": "high|medium|low"}
}

Rules:
- Set value to null for any field not found or not readable in the document
- Never guess or fabricate values
- For dates, use YYYY-MM-DD format only; set null if date is unreadable or ambiguous
- For amounts, return decimal strings (e.g. "1234.50"); set null if unreadable
- For currency, return ISO 4217 code (e.g. "INR", "USD")
"""  # noqa: E501 — sent verbatim


class _SchemaField(BaseModel):
    value: str | None
    confidence: Literal["high", "medium", "low"]


class _SchemaInvoice(BaseModel):
    """response_schema mirroring EXTRACTION_FIELDS, so Gemini returns strict JSON."""

    party_name: _SchemaField
    party_gstin: _SchemaField
    party_address: _SchemaField
    invoice_number: _SchemaField
    invoice_date: _SchemaField
    due_date: _SchemaField
    subtotal: _SchemaField
    discount: _SchemaField
    tax_amount: _SchemaField
    total: _SchemaField
    currency: _SchemaField


_FENCE_RE = re.compile(r"^\s*```(?:json|JSON)?\s*\n?(.*?)\n?\s*```\s*$", re.DOTALL)
_NULL_STRINGS = {"", "null", "none", "n/a"}
_CONFIDENCES = {"high", "medium", "low"}


def strip_code_fences(text: str) -> str:
    """Remove a ```json ... ``` (or bare ```) wrapper if the model added one anyway."""
    match = _FENCE_RE.match(text)
    return match.group(1) if match else text.strip()


def _clean_value(value) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        value = str(value)
    if not isinstance(value, str):
        return None
    value = value.strip()
    return None if value.lower() in _NULL_STRINGS else value


def parse_extraction(parsed: object, raw_response: dict | None = None) -> ExtractionResult:
    """Turn the model's JSON into an ExtractionResult.

    status: 'success' when every field has a value, 'partial' when some do,
    'failed' when none do (or the JSON isn't the expected object).
    """
    if not isinstance(parsed, dict):
        return ExtractionResult(
            status="failed", fields={}, raw_response=raw_response, error_code="invalid_response"
        )
    fields: dict[str, FieldValue] = {}
    for name in EXTRACTION_FIELDS:
        entry = parsed.get(name)
        value = _clean_value(entry.get("value")) if isinstance(entry, dict) else None
        confidence = entry.get("confidence") if isinstance(entry, dict) else None
        if confidence not in _CONFIDENCES:
            confidence = "low"
        fields[name] = FieldValue(value=value, confidence=confidence)
    found = sum(1 for f in fields.values() if f.value is not None)
    if found == 0:
        status: ExtractionStatus = "failed"
    elif found == len(EXTRACTION_FIELDS):
        status = "success"
    else:
        status = "partial"
    return ExtractionResult(
        status=status,
        fields=fields,
        raw_response=raw_response,
        error_code="no_invoice_data" if status == "failed" else None,
    )


def classify_failure(exc: Exception) -> str:
    """The ERROR_MESSAGES key for an exception raised while calling or parsing Gemini."""
    if isinstance(exc, genai_errors.APIError):
        code = exc.code or 0
        if code == 429:
            return "quota_exceeded"
        if code in (401, 403):
            return "auth_failed"
        if code in (400, 413, 415, 422):
            return "unreadable_file"
        if code == 504:
            return "timeout"
        if code >= 500:
            return "service_unavailable"
        return "unknown"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, json.JSONDecodeError | PydanticValidationError):
        return "invalid_response"
    return "unknown"


_AUDIT_EXCLUDE = {"sdk_http_response", "automatic_function_calling_history"}


def failure_reason(exc: Exception) -> str:
    """The exception's message, safe to log: never document contents, the raw API
    response body or the API key.

    - Gemini API errors: the API's status and message only (str() would embed the whole
      error response body).
    - Invalid JSON from the model: the parser's message, not the text it choked on.
    - Schema validation errors: field locations and error types, not the input values.
    """
    if isinstance(exc, genai_errors.APIError):
        reason = f"{exc.code} {exc.status}: {exc.message}"
    elif isinstance(exc, json.JSONDecodeError):
        reason = f"model returned invalid JSON ({exc.msg})"
    elif isinstance(exc, PydanticValidationError):
        problems = ", ".join(
            f"{'.'.join(str(part) for part in err['loc'])}: {err['type']}"
            for err in exc.errors(include_input=False)[:5]
        )
        reason = f"{exc.error_count()} validation error(s): {problems}"
    else:
        reason = str(exc)
    return reason[:500]


def _audit_copy(response) -> dict:
    """A JSON-safe copy of the API response for ExtractionRecord.raw_response.

    Excluded: HTTP response headers, and the function-calling history, which echoes the
    request back (the whole document as base64). The API key is never in a response.
    """
    dump = getattr(response, "model_dump", None)
    raw = None
    if callable(dump):
        try:
            raw = dump(mode="json", exclude_none=True, exclude=_AUDIT_EXCLUDE)
        except Exception:  # noqa: BLE001 — audit copy is best effort
            raw = None
    if not isinstance(raw, dict):
        raw = {"text": getattr(response, "text", None)}
    return json.loads(json.dumps(raw, default=str))


class GeminiExtractionService(ExtractionService):
    """Google Gemini via the google-genai SDK (model and key from settings)."""

    def __init__(self) -> None:
        self.model_name = settings.GEMINI_MODEL
        self.api_key = settings.GEMINI_API_KEY
        self.timeout_seconds = settings.EXTRACTION_TIMEOUT_SECONDS

    def extract(self, file_path: str, mime_type: str) -> ExtractionResult:
        if not self.api_key:
            logger.warning("GEMINI_API_KEY is not set; skipping extraction.")
            return ExtractionResult(
                status="failed", fields={}, raw_response=None, error_code="not_configured"
            )
        try:
            data = Path(file_path).read_bytes()
            response = self._generate_with_timeout(data, mime_type)
            text = response.text or ""
            parsed = json.loads(strip_code_fences(text))
            return parse_extraction(parsed, raw_response=_audit_copy(response))
        except Exception as exc:  # noqa: BLE001 — extraction must never break the upload flow
            code = classify_failure(exc)
            logger.warning(
                "Gemini extraction failed (%s): %s: %s",
                code,
                type(exc).__name__,
                failure_reason(exc),
            )
            return ExtractionResult(status="failed", fields={}, raw_response=None, error_code=code)

    def _generate_with_timeout(self, data: bytes, mime_type: str):
        """Call Gemini with a hard wall-clock deadline.

        The SDK's HttpOptions timeout bounds each HTTP request; the thread deadline
        also bounds retries. (A signal-based alarm isn't usable: SIGALRM doesn't exist on
        Windows and signals only work in the main thread, not in request threads.)
        """
        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(self._generate, data, mime_type)
        try:
            return future.result(timeout=self.timeout_seconds)
        except FutureTimeout as exc:
            raise TimeoutError(f"Extraction exceeded {self.timeout_seconds}s") from exc
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    def _generate(self, data: bytes, mime_type: str):
        client = genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(timeout=self.timeout_seconds * 1000),
        )
        # Part.from_bytes sends the bytes as base64 inline_data with their MIME type,
        # which covers text PDFs, scanned PDFs and images alike.
        return client.models.generate_content(
            model=self.model_name,
            contents=[types.Part.from_bytes(data=data, mime_type=mime_type), EXTRACTION_PROMPT],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=_SchemaInvoice,
                temperature=0,
                # No tools are used; this also keeps the request out of the response.
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            ),
        )


def get_extraction_service() -> ExtractionService:
    """The service named in settings.EXTRACTION_SERVICE."""
    return import_string(settings.EXTRACTION_SERVICE)()
