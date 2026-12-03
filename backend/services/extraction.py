"""AI extraction behind a swappable interface (ARCHITECTURE.md section 9).

Phase 0 ships only the stub; GeminiExtractionService arrives in Phase 4.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from django.conf import settings
from django.utils.module_loading import import_string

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


@dataclass(frozen=True)
class ExtractionResult:
    status: ExtractionStatus
    fields: dict[str, FieldValue] = field(default_factory=dict)
    raw_response: dict | None = None  # stored in ExtractionRecord for audit

    @classmethod
    def failed(cls) -> ExtractionResult:
        """All fields null, so the user falls back to a manual form."""
        return cls(
            status="failed",
            fields={name: FieldValue(value=None, confidence="low") for name in EXTRACTION_FIELDS},
            raw_response=None,
        )


class ExtractionService:
    def extract(self, file_path: str, mime_type: str) -> ExtractionResult:
        raise NotImplementedError


class StubExtractionService(ExtractionService):
    """Placeholder until Phase 4: always fails, which exercises the manual-entry fallback."""

    def extract(self, file_path: str, mime_type: str) -> ExtractionResult:
        return ExtractionResult.failed()


def get_extraction_service() -> ExtractionService:
    """The service named in settings.EXTRACTION_SERVICE."""
    return import_string(settings.EXTRACTION_SERVICE)()
