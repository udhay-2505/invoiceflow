"""GeminiExtractionService with the google-genai client mocked (no real API calls)."""

import json
import time
from types import SimpleNamespace
from unittest import mock

import pytest

from services import extraction as ex
from services.extraction import EXTRACTION_FIELDS, GeminiExtractionService, strip_code_fences

FULL = {
    "party_name": {"value": "Sharma Textiles", "confidence": "high"},
    "party_gstin": {"value": "27AAPFU0939F1ZV", "confidence": "high"},
    "party_address": {"value": "12 MG Road, Pune", "confidence": "medium"},
    "invoice_number": {"value": "INV-001", "confidence": "high"},
    "invoice_date": {"value": "2026-11-01", "confidence": "high"},
    "due_date": {"value": "2026-12-01", "confidence": "medium"},
    "subtotal": {"value": "1000.00", "confidence": "high"},
    "discount": {"value": "0.00", "confidence": "high"},
    "tax_amount": {"value": "180.00", "confidence": "high"},
    "total": {"value": "1180.00", "confidence": "high"},
    "currency": {"value": "INR", "confidence": "high"},
}


@pytest.fixture
def pdf_path(tmp_path):
    path = tmp_path / "invoice.pdf"
    path.write_bytes(b"%PDF-1.4\n%%EOF\n")
    return str(path)


@pytest.fixture
def gemini(settings):
    settings.GEMINI_API_KEY = "test-key"
    settings.GEMINI_MODEL = "gemini-2.5-flash"
    settings.EXTRACTION_TIMEOUT_SECONDS = 2
    with mock.patch.object(ex.genai, "Client") as client_cls:
        yield client_cls


def respond_with(client_cls, text: str):
    client_cls.return_value.models.generate_content.return_value = SimpleNamespace(text=text)


def test_successful_extraction(gemini, pdf_path):
    respond_with(gemini, json.dumps(FULL))
    result = GeminiExtractionService().extract(pdf_path, "application/pdf")
    assert result.status == "success"
    assert set(result.fields) == set(EXTRACTION_FIELDS)
    assert result.fields["invoice_number"].value == "INV-001"
    assert result.fields["due_date"].confidence == "medium"
    assert result.raw_response == {"text": json.dumps(FULL)}


def test_sends_file_bytes_inline_with_model_and_prompt(gemini, pdf_path):
    respond_with(gemini, json.dumps(FULL))
    GeminiExtractionService().extract(pdf_path, "application/pdf")
    gemini.assert_called_once()
    assert gemini.call_args.kwargs["api_key"] == "test-key"
    assert gemini.call_args.kwargs["http_options"].timeout == 2000  # ms
    call = gemini.return_value.models.generate_content.call_args.kwargs
    assert call["model"] == "gemini-2.5-flash"
    part, prompt = call["contents"]
    assert part.inline_data.data == b"%PDF-1.4\n%%EOF\n"
    assert part.inline_data.mime_type == "application/pdf"
    assert prompt == ex.EXTRACTION_PROMPT
    assert call["config"].response_mime_type == "application/json"


def test_partial_extraction(gemini, pdf_path):
    partial = {**FULL, "due_date": {"value": None, "confidence": "low"}}
    partial["discount"] = {"value": "null", "confidence": "low"}
    respond_with(gemini, json.dumps(partial))
    result = GeminiExtractionService().extract(pdf_path, "application/pdf")
    assert result.status == "partial"
    assert result.fields["due_date"].value is None
    assert result.fields["discount"].value is None  # "null" string treated as null
    assert result.fields["total"].value == "1180.00"


def test_all_null_is_failed(gemini, pdf_path):
    respond_with(gemini, json.dumps({k: {"value": None, "confidence": "low"} for k in FULL}))
    assert GeminiExtractionService().extract(pdf_path, "application/pdf").status == "failed"


def test_api_exception_returns_failed(gemini, pdf_path):
    gemini.return_value.models.generate_content.side_effect = RuntimeError("503 unavailable")
    result = GeminiExtractionService().extract(pdf_path, "application/pdf")
    assert result.status == "failed"
    assert result.fields == {}
    assert result.raw_response is None


def test_malformed_json_returns_failed(gemini, pdf_path):
    respond_with(gemini, "Sorry, I can't read this invoice.")
    result = GeminiExtractionService().extract(pdf_path, "application/pdf")
    assert (result.status, result.fields, result.raw_response) == ("failed", {}, None)


def test_non_object_json_returns_failed(gemini, pdf_path):
    respond_with(gemini, "[1, 2, 3]")
    assert GeminiExtractionService().extract(pdf_path, "application/pdf").status == "failed"


@pytest.mark.parametrize(
    "wrapper",
    ["```json\n{body}\n```", "```\n{body}\n```", "  ```JSON {body} ```  ", "{body}"],
)
def test_markdown_wrapped_json_is_stripped(gemini, pdf_path, wrapper):
    respond_with(gemini, wrapper.replace("{body}", json.dumps(FULL)))
    result = GeminiExtractionService().extract(pdf_path, "application/pdf")
    assert result.status == "success"
    assert result.fields["total"].value == "1180.00"


def test_timeout_error_returns_failed(gemini, pdf_path):
    gemini.return_value.models.generate_content.side_effect = TimeoutError("timed out")
    result = GeminiExtractionService().extract(pdf_path, "application/pdf")
    assert (result.status, result.fields) == ("failed", {})


def test_slow_call_hits_hard_deadline(gemini, pdf_path, settings):
    settings.EXTRACTION_TIMEOUT_SECONDS = 1

    def slow(*args, **kwargs):
        time.sleep(3)
        return SimpleNamespace(text=json.dumps(FULL))

    gemini.return_value.models.generate_content.side_effect = slow
    started = time.monotonic()
    result = GeminiExtractionService().extract(pdf_path, "application/pdf")
    assert result.status == "failed"
    assert time.monotonic() - started < 2.5


def test_missing_file_returns_failed(gemini, tmp_path):
    result = GeminiExtractionService().extract(str(tmp_path / "gone.pdf"), "application/pdf")
    assert result.status == "failed"


def test_no_api_key_skips_call(settings, pdf_path):
    settings.GEMINI_API_KEY = ""
    with mock.patch.object(ex.genai, "Client") as client_cls:
        result = GeminiExtractionService().extract(pdf_path, "application/pdf")
    client_cls.assert_not_called()
    assert result.status == "failed"


def test_bad_confidence_and_value_types_are_normalised(gemini, pdf_path):
    weird = {**FULL, "total": {"value": 1180.5, "confidence": "very sure"}}
    weird["invoice_number"] = {"value": "  INV-9  ", "confidence": "high"}
    respond_with(gemini, json.dumps(weird))
    result = GeminiExtractionService().extract(pdf_path, "application/pdf")
    assert result.fields["total"].value == "1180.5"
    assert result.fields["total"].confidence == "low"
    assert result.fields["invoice_number"].value == "INV-9"


def test_audit_copy_drops_http_headers():
    response = mock.Mock()
    response.model_dump.return_value = {"candidates": [], "model_version": "gemini-2.5-flash"}
    raw = ex._audit_copy(response)
    assert raw == {"candidates": [], "model_version": "gemini-2.5-flash"}
    excluded = response.model_dump.call_args.kwargs["exclude"]
    assert {"sdk_http_response", "automatic_function_calling_history"} <= excluded


def test_automatic_function_calling_disabled(gemini, pdf_path):
    respond_with(gemini, json.dumps(FULL))
    GeminiExtractionService().extract(pdf_path, "application/pdf")
    config = gemini.return_value.models.generate_content.call_args.kwargs["config"]
    assert config.automatic_function_calling.disable is True


def test_strip_code_fences_leaves_plain_text():
    assert strip_code_fences('  {"a": 1}  ') == '{"a": 1}'


class TestSettingsChecks:
    def run(self):
        from apps.extraction.checks import extraction_settings

        return {w.id for w in extraction_settings()}

    def test_good_config_has_no_warnings(self, settings):
        settings.EXTRACTION_SERVICE = "services.extraction.GeminiExtractionService"
        settings.GEMINI_API_KEY = "k"
        settings.GEMINI_MODEL = "gemini-3.5-flash"
        assert self.run() == set()

    def test_missing_key_and_malformed_model_warn(self, settings):
        settings.EXTRACTION_SERVICE = "services.extraction.GeminiExtractionService"
        settings.GEMINI_API_KEY = ""
        settings.GEMINI_MODEL = "gemini-2.5-flashBefore Phase 1, initialize Git"
        assert self.run() == {"extraction.W001", "extraction.W002"}

    def test_stub_service_skips_checks(self, settings):
        settings.EXTRACTION_SERVICE = "services.extraction.StubExtractionService"
        settings.GEMINI_API_KEY = ""
        assert self.run() == set()


# --- failure logging: the message, never document data or the raw API body ---------


def logged_failure(caplog) -> str:
    messages = [r.getMessage() for r in caplog.records if "extraction failed" in r.getMessage()]
    assert len(messages) == 1, messages
    return messages[0]


def test_api_error_logs_status_and_message_not_raw_body(gemini, pdf_path, caplog):
    from google.genai import errors

    body = {
        "error": {
            "code": 404,
            "message": "This model models/x is no longer available.",
            "status": "NOT_FOUND",
            "details": [{"raw": "RAW-RESPONSE-BODY"}],
        }
    }
    gemini.return_value.models.generate_content.side_effect = errors.ClientError(404, body)
    with caplog.at_level("WARNING"):
        GeminiExtractionService().extract(pdf_path, "application/pdf")
    message = logged_failure(caplog)
    assert "ClientError: 404 NOT_FOUND: This model models/x is no longer available." in message
    assert "RAW-RESPONSE-BODY" not in message
    assert "test-key" not in message


def test_generic_error_logs_full_message(gemini, pdf_path, caplog):
    gemini.return_value.models.generate_content.side_effect = RuntimeError("503 unavailable")
    with caplog.at_level("WARNING"):
        GeminiExtractionService().extract(pdf_path, "application/pdf")
    assert "RuntimeError: 503 unavailable" in logged_failure(caplog)


def test_invalid_json_logs_parser_message_not_model_text(gemini, pdf_path, caplog):
    respond_with(gemini, "Invoice for Sharma Textiles, total 1180")
    with caplog.at_level("WARNING"):
        GeminiExtractionService().extract(pdf_path, "application/pdf")
    message = logged_failure(caplog)
    assert "JSONDecodeError: model returned invalid JSON (Expecting value)" in message
    assert "Sharma" not in message


def test_validation_error_logs_locations_not_values():
    from pydantic import BaseModel

    class Model(BaseModel):
        total: int

    try:
        Model(total="SECRET-INVOICE-VALUE")
    except Exception as exc:  # noqa: BLE001
        reason = ex.failure_reason(exc)
    assert reason.startswith("1 validation error(s): total: int_parsing")
    assert "SECRET-INVOICE-VALUE" not in reason


# --- failure classification (audit): the user sees why, never the raw error -------------


def _api_error(code: int, status: str):
    from google.genai import errors

    body = {"error": {"code": code, "message": "secret details", "status": status}}
    cls = errors.ClientError if code < 500 else errors.ServerError
    return cls(code, body)


@pytest.mark.parametrize(
    ("code", "status", "expected"),
    [
        (429, "RESOURCE_EXHAUSTED", "quota_exceeded"),
        (400, "INVALID_ARGUMENT", "unreadable_file"),
        (403, "PERMISSION_DENIED", "auth_failed"),
        (503, "UNAVAILABLE", "service_unavailable"),
        (504, "DEADLINE_EXCEEDED", "timeout"),
        (404, "NOT_FOUND", "unknown"),
    ],
)
def test_api_errors_are_classified(gemini, pdf_path, code, status, expected):
    gemini.return_value.models.generate_content.side_effect = _api_error(code, status)
    result = GeminiExtractionService().extract(pdf_path, "application/pdf")
    assert result.status == "failed"
    assert result.error_code == expected
    assert "secret" not in ex.error_message(result.error_code)


def test_failure_codes_for_other_errors(gemini, pdf_path, settings):
    respond_with(gemini, "not json")
    assert GeminiExtractionService().extract(pdf_path, "application/pdf").error_code == (
        "invalid_response"
    )
    respond_with(gemini, json.dumps({name: {"value": None, "confidence": "low"} for name in FULL}))
    assert GeminiExtractionService().extract(pdf_path, "application/pdf").error_code == (
        "no_invoice_data"
    )
    respond_with(gemini, json.dumps(FULL))
    assert GeminiExtractionService().extract(pdf_path, "application/pdf").error_code is None
    settings.GEMINI_API_KEY = ""
    assert GeminiExtractionService().extract(pdf_path, "application/pdf").error_code == (
        "not_configured"
    )


def test_every_code_has_a_message():
    for code in ex.ERROR_MESSAGES:
        assert ex.error_message(code)
    assert ex.error_message("made_up") == ex.ERROR_MESSAGES["unknown"]
    assert ex.error_message(None) is None
