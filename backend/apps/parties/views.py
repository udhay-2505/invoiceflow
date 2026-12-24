"""Parties and custom-field definitions. Every queryset is scoped by WorkspaceScopeMixin."""

from django.db.models import Prefetch, Q, RestrictedError
from django.http import HttpResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from apps.invoices.services import party_activity
from apps.parties import importer
from apps.parties.models import CustomFieldDefinition, CustomFieldValue, Party
from apps.parties.serializers import CustomFieldDefinitionSerializer, PartySerializer
from apps.workspaces.audit import diff, log_action
from apps.workspaces.mixins import WorkspaceContextMixin, WorkspaceScopeMixin
from invoiceflow.utils.exceptions import Conflict
from invoiceflow.utils.pagination import StandardPagination
from invoiceflow.utils.views import EnvelopeMixin
from services.client_intelligence import party_financial_profile
from utils.xlsx_import import parse_decisions, xlsx_response

HTTP_METHODS = ["get", "post", "put", "delete", "head", "options"]

# type=customer also returns 'both' parties (they are customers too); likewise supplier.
TYPE_FILTERS = {
    "customer": Q(type__in=["customer", "both"]),
    "supplier": Q(type__in=["supplier", "both"]),
    "both": Q(type="both"),
    "other": Q(type="other"),
}
SORT_FIELDS = {"display_name", "-display_name", "created_at", "-created_at"}
TRUE_VALUES = {"true", "1"}
FALSE_VALUES = {"false", "0"}


PARTY_AUDIT_FIELDS = (
    "type",
    "custom_type",
    "display_name",
    "company_name",
    "contact_person",
    "email",
    "phone",
    "billing_address",
    "gstin",
    "pan",
    "bank_account_number",
    "notes",
    "is_archived",
    "reminder_opt_out",
)


def party_snapshot(party_id) -> dict:
    """Audit-relevant party fields, custom values as "custom:<label>" (fresh from the DB)."""
    party = Party.objects.prefetch_related("custom_values__definition").get(pk=party_id)
    snapshot = {field: getattr(party, field) for field in PARTY_AUDIT_FIELDS}
    for value in party.custom_values.all():
        snapshot[f"custom:{value.definition.label}"] = value.value_text
    return snapshot


def definition_snapshot(definition: CustomFieldDefinition) -> dict:
    return {
        "label": definition.label,
        "field_type": definition.field_type,
        "format": definition.format,
        "dropdown_options": definition.dropdown_options,
        "is_required": definition.is_required,
        "sort_order": definition.sort_order,
    }


class PartyViewSet(
    EnvelopeMixin, WorkspaceScopeMixin, WorkspaceContextMixin, viewsets.ModelViewSet
):
    """
    GET    /api/parties/        ?type=&custom_type=&is_archived=&search=&sort=&page=&page_size=
    GET    /api/parties/custom-types/   distinct custom party types in this workspace
    POST   /api/parties/
    GET    /api/parties/{id}/   + "invoices" (latest 10 confirmed, non-archived) and
                                "payment_summary" (same invoices)
    PUT    /api/parties/{id}/   partial update (single-party responses carry the activity fields)
    DELETE /api/parties/{id}/   archives; ?hard=true deletes permanently
    GET    /api/parties/import/template/   parties_template.xlsx
    POST   /api/parties/import/preview/    file -> rows with new/duplicate/error (saves nothing)
    POST   /api/parties/import/confirm/    file + decisions {"<row>": "update"} -> summary
    """

    serializer_class = PartySerializer
    pagination_class = StandardPagination
    http_method_names = HTTP_METHODS
    queryset = Party.objects.prefetch_related(
        Prefetch(
            "custom_values",
            queryset=CustomFieldValue.objects.select_related("definition"),
        )
    )

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != "list":
            return qs
        params = self.request.query_params

        party_type = params.get("type")
        if party_type:
            if party_type not in TYPE_FILTERS:
                raise ValidationError({"type": ["Must be customer, supplier, both or other."]})
            qs = qs.filter(TYPE_FILTERS[party_type])

        custom_type = " ".join(params.get("custom_type", "").split())
        if custom_type:
            qs = qs.filter(type=Party.Type.OTHER, custom_type__iexact=custom_type)

        archived = params.get("is_archived", "false").lower()
        if archived not in TRUE_VALUES | FALSE_VALUES:
            raise ValidationError({"is_archived": ["Must be true or false."]})
        qs = qs.filter(is_archived=archived in TRUE_VALUES)

        search = params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(display_name__icontains=search) | Q(custom_type__icontains=search))

        sort = params.get("sort", "display_name")
        if sort not in SORT_FIELDS:
            raise ValidationError({"sort": [f"Must be one of {', '.join(sorted(SORT_FIELDS))}."]})
        return qs.order_by(sort, "id")

    def _with_activity(self, response: Response) -> Response:
        """Add the party's invoices and payment summary to a single-party response."""
        party_id = response.data["id"]
        party = Party.objects.get(pk=party_id, workspace=self.get_workspace())
        response.data.update(party_activity(party, self.get_workspace()))
        return response

    def retrieve(self, request: Request, *args, **kwargs) -> Response:
        return self._with_activity(super().retrieve(request, *args, **kwargs))

    def create(self, request: Request, *args, **kwargs) -> Response:
        response = super().create(request, *args, **kwargs)
        party = Party.objects.get(pk=response.data["id"], workspace=self.get_workspace())
        log_action(
            request, party, "created", {"display_name": party.display_name, "type": party.type}
        )
        return self._with_activity(response)

    def update(self, request: Request, *args, **kwargs) -> Response:
        # Partial semantics (Phase 13): fields left out keep their values, so e.g. the
        # reminder opt-out toggle can send just {"reminder_opt_out": false}.
        kwargs["partial"] = True
        party = self.get_object()
        before = party_snapshot(party.pk)
        response = super().update(request, *args, **kwargs)
        changes = diff(before, party_snapshot(party.pk))
        if changes:
            log_action(request, party, "updated", changes)
        return self._with_activity(response)

    # --- Excel import (template -> preview -> confirm); see apps/parties/importer.py ---

    @action(detail=False, methods=["get"], url_path="import/template")
    def import_template(self, request: Request) -> HttpResponse:
        return xlsx_response(importer.template(), "parties_template.xlsx")

    @action(
        detail=False, methods=["post"], url_path="import/preview", parser_classes=[MultiPartParser]
    )
    def import_preview(self, request: Request) -> Response:
        """Validate the uploaded file; nothing is saved."""
        results, sample_rows = importer.analyse(self.get_workspace(), request.FILES.get("file"))
        return Response(importer.preview_payload(results, sample_rows))

    @action(
        detail=False, methods=["post"], url_path="import/confirm", parser_classes=[MultiPartParser]
    )
    def import_confirm(self, request: Request) -> Response:
        """Import the file again sent, with {"<row>": "update"} for duplicates to update."""
        decisions = parse_decisions(request.data.get("decisions"))
        summary = importer.confirm(
            request, self.get_workspace(), request.FILES.get("file"), decisions
        )
        return Response(summary)

    @action(detail=True, methods=["get"], url_path="financial-profile")
    def financial_profile(self, request: Request, pk=None) -> Response:
        """Customer and vendor metrics, fetched separately so the profile page loads fast."""
        party = self.get_object()
        return Response(party_financial_profile(self.get_workspace(), party.pk))

    @action(detail=False, methods=["get"], url_path="custom-types")
    def custom_types(self, request: Request) -> Response:
        """Labels already used for 'other' parties, for the form's suggestions."""
        types = (
            Party.objects.filter(workspace=self.get_workspace(), type=Party.Type.OTHER)
            .values_list("custom_type", flat=True)
            .distinct()
            .order_by("custom_type")
        )
        return Response(list(types))

    def destroy(self, request: Request, *args, **kwargs) -> Response:
        party = self.get_object()
        if request.query_params.get("hard", "").lower() in TRUE_VALUES:
            party_id = party.pk
            snapshot = {"display_name": party.display_name, "type": party.type}
            try:
                party.delete()
            except RestrictedError as exc:  # invoices reference it (invoices.party is RESTRICT)
                raise Conflict(
                    "This party has invoices, so it can't be deleted. Archive it instead."
                ) from exc
            log_action(request, party, "deleted", snapshot, entity_type="party", entity_id=party_id)
        elif not party.is_archived:
            party.is_archived = True
            party.save(update_fields=["is_archived", "updated_at"])
            log_action(request, party, "archived")
        return Response(status=status.HTTP_204_NO_CONTENT)


class CustomFieldDefinitionViewSet(
    EnvelopeMixin, WorkspaceScopeMixin, WorkspaceContextMixin, viewsets.ModelViewSet
):
    """
    GET/POST          /api/custom-fields/
    GET/PUT/DELETE    /api/custom-fields/{id}/   (delete cascades to the stored values)
    """

    serializer_class = CustomFieldDefinitionSerializer
    queryset = CustomFieldDefinition.objects.all()
    http_method_names = HTTP_METHODS
    pagination_class = None  # a handful per workspace

    def perform_create(self, serializer):
        super().perform_create(serializer)
        log_action(
            self.request, serializer.instance, "created", definition_snapshot(serializer.instance)
        )

    def perform_update(self, serializer):
        before = definition_snapshot(serializer.instance)
        super().perform_update(serializer)
        changes = diff(before, definition_snapshot(serializer.instance))
        if changes:
            log_action(self.request, serializer.instance, "updated", changes)

    def perform_destroy(self, instance):
        definition_id, snapshot = instance.pk, definition_snapshot(instance)
        super().perform_destroy(instance)
        log_action(
            self.request,
            instance,
            "deleted",
            snapshot,
            entity_type="custom_field_definition",
            entity_id=definition_id,
        )
