"""Items catalog endpoints. Every queryset is scoped by WorkspaceScopeMixin.

GET    /api/items/          active items; ?search= (name or HSN), ?include_inactive=true
POST   /api/items/
GET    /api/items/{id}/     (inactive items too)
PUT    /api/items/{id}/     partial semantics; is_active=true restores a removed item
DELETE /api/items/{id}/     soft delete (is_active=False) -> 204

Another workspace's item is 403 (WorkspaceScopeMixin.get_object).
"""

from django.db.models import Q
from rest_framework import status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from apps.items.models import Item
from apps.items.serializers import ItemSerializer
from apps.workspaces.audit import diff, log_action
from apps.workspaces.mixins import WorkspaceContextMixin, WorkspaceScopeMixin
from invoiceflow.utils.fields import paise_to_str
from invoiceflow.utils.pagination import StandardPagination
from invoiceflow.utils.views import EnvelopeMixin

TRUE_VALUES = {"true", "1"}
FALSE_VALUES = {"false", "0"}


def item_snapshot(item: Item) -> dict:
    return {
        "name": item.name,
        "description": item.description,
        "unit_price": paise_to_str(item.unit_price_paise),
        "hsn_code": item.hsn_code,
        "gst_rate_bps": item.gst_rate_bps,
        "unit": item.unit,
        "is_active": item.is_active,
    }


class ItemViewSet(EnvelopeMixin, WorkspaceScopeMixin, WorkspaceContextMixin, viewsets.ModelViewSet):
    serializer_class = ItemSerializer
    queryset = Item.objects.all()
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "put", "delete", "head", "options"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != "list":
            return qs
        params = self.request.query_params
        include_inactive = params.get("include_inactive", "false").lower()
        if include_inactive not in TRUE_VALUES | FALSE_VALUES:
            raise ValidationError({"include_inactive": ["Must be true or false."]})
        if include_inactive in FALSE_VALUES:
            qs = qs.filter(is_active=True)
        search = params.get("search", "").strip()
        if search:
            qs = qs.filter(Q(name__icontains=search) | Q(hsn_code__startswith=search))
        return qs.order_by("-is_active", "name", "id")

    def update(self, request: Request, *args, **kwargs) -> Response:
        kwargs["partial"] = True  # fields left out keep their values
        return super().update(request, *args, **kwargs)

    def perform_create(self, serializer):
        super().perform_create(serializer)
        log_action(self.request, serializer.instance, "created", item_snapshot(serializer.instance))

    def perform_update(self, serializer):
        before = item_snapshot(serializer.instance)
        super().perform_update(serializer)
        changes = diff(before, item_snapshot(serializer.instance))
        if changes:
            log_action(self.request, serializer.instance, "updated", changes)

    def destroy(self, request: Request, *args, **kwargs) -> Response:
        """Soft delete: the item disappears from the catalog; invoice lines keep their copy."""
        item = self.get_object()
        if item.is_active:
            item.is_active = False
            item.save(update_fields=["is_active", "updated_at"])
            log_action(request, item, "deleted", {"name": item.name})
        return Response(status=status.HTTP_204_NO_CONTENT)
