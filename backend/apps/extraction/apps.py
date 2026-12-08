from django.apps import AppConfig


class ExtractionConfig(AppConfig):
    name = "apps.extraction"
    label = "extraction"

    def ready(self) -> None:
        from apps.extraction import checks  # noqa: F401 — registers the system checks
