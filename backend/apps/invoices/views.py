"""Invoice endpoints. Every queryset is scoped by WorkspaceScopeMixin."""

from uuid import UUID

from django.db.models import F, Q
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from apps.invoices import services
from apps.invoices.models import Invoice
from apps.invoices.serializers import InvoiceSerializer, InvoiceUpdateSerializer
from apps.workspaces.mixins import WorkspaceContextMixin, WorkspaceScopeMixin
from invoiceflow.utils.pagination import StandardPagination
from invoiceflow.utils.views import EnvelopeMixin

# ?sort= values (prefix "-" for descending) -> model field.
SORT_FIELDS = {
    "invoice_date": "invoice_date",
    "due_date": "due_date",
    "total_paise": "total_paise",
    "total": "total_paise",
    "invoice_number": "invoice_number",
}
DEFAULT_SORT = "-invoice_date"


class InvoiceViewSet(
    EnvelopeMixin,
    WorkspaceScopeMixin,
    WorkspaceContextMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET    /api/invoices/               confirmed only; ?direction=&party_id=&search=&sort=&page=
    GET    /api/invoices/{id}/          pending_review or confirmed
    PUT    /api/invoices/{id}/          review/edit fields (never review_status)
    POST   /api/invoices/{id}/confirm/  pending_review -> confirmed (+ duplicate warning)
    DELETE /api/invoices/{id}/          pending_review only; removes its documents too

    There is no create: invoices only come from POST /api/documents/upload/.
    """

    queryset = Invoice.objects.select_related("party").prefetch_related("documents")
    serializer_class = InvoiceSerializer
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "put", "delete", "head", "options"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != "list":
            return qs
        # Pending-review invoices never appear in lists.
        qs = qs.filter(review_status=Invoice.ReviewStatus.CONFIRMED)
        qs = services.annotate_status(qs, self.get_workspace())
        params = self.request.query_params

        direction = params.get("direction")
        if direction:
            if direction not in Invoice.Direction.values:
                raise ValidationError({"direction": ["Must be incoming or outgoing."]})
            qs = qs.filter(direction=direction)

        party_id = params.get("party_id")
        if party_id:
            try:
                qs = qs.filter(party_id=UUID(party_id))
            except ValueError as exc:
                raise ValidationError({"party_id": ["Must be a valid id."]}) from exc

        search = params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(invoice_number__icontains=search) | Q(description__icontains=search))

        sort = params.get("sort", DEFAULT_SORT)
        field = SORT_FIELDS.get(sort.removeprefix("-"))
        if field is None:
            raise ValidationError({"sort": [f"Must be one of {', '.join(SORT_FIELDS)}."]})
        order = F(field).desc(nulls_last=True) if sort.startswith("-") else F(field).asc()
        return qs.order_by(order, "-created_at", "id")

    def update(self, request: Request, *args, **kwargs) -> Response:
        """Partial semantics: fields left out of the body keep their current values."""
        invoice = self.get_object()
        serializer = InvoiceUpdateSerializer(
            invoice, data=request.data, partial=True, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(self._detail(invoice.pk))

    @action(detail=True, methods=["post"])
    def confirm(self, request: Request, pk=None) -> Response:
        invoice = self.get_object()  # scoped: 404 for other workspaces
        try:
            invoice, duplicates = services.confirm_invoice(invoice.pk, self.get_workspace())
        except services.ConfirmationError as exc:
            raise ValidationError(exc.fields) from exc
        data = self._detail(invoice.pk)
        data["duplicate_warning"] = bool(duplicates)
        data["duplicate_invoice_ids"] = [str(i) for i in duplicates]
        return Response(data)

    def destroy(self, request: Request, *args, **kwargs) -> Response:
        invoice = self.get_object()
        invoice_id = str(invoice.pk)  # Django clears pk on delete
        deleted_documents = services.delete_pending_invoice(invoice)
        return Response({"id": invoice_id, "deleted_documents": deleted_documents})

    def _detail(self, pk) -> dict:
        fresh = self.get_queryset().get(pk=pk)
        return InvoiceSerializer(fresh, context=self.get_serializer_context()).data
