from django.test import override_settings

from services.extraction import (
    EXTRACTION_FIELDS,
    StubExtractionService,
    get_extraction_service,
)


def test_stub_always_fails_with_all_null_fields():
    result = StubExtractionService().extract("whatever.pdf", "application/pdf")
    assert result.status == "failed"
    assert result.raw_response is None
    assert set(result.fields) == set(EXTRACTION_FIELDS)
    assert all(field.value is None for field in result.fields.values())


def test_service_is_chosen_from_settings():
    with override_settings(EXTRACTION_SERVICE="services.extraction.StubExtractionService"):
        assert isinstance(get_extraction_service(), StubExtractionService)
