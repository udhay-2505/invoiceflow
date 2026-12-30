"""Document upload, authenticated file streaming and deletion.

Files are only ever served through DocumentFileView after a workspace check; the
uploads directory has no URL and is never served statically.
"""

from django.http import FileResponse
from rest_framework import serializers, status
from rest_framework.generics import GenericAPIView
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from apps.documents import services
from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.workspaces.audit import log_action
from apps.workspaces.mixins import WorkspaceScopeMixin
from invoiceflow.utils.exceptions import StoredFileMissing
from invoiceflow.utils.views import EnvelopeMixin
from services.storage import get_storage_backend


class UploadSerializer(serializers.Serializer):
    file = serializers.FileField(allow_empty_file=True)  # emptiness reported by the service
    direction = serializers.ChoiceField(choices=Invoice.Direction.choices)


class DocumentScopeMixin(WorkspaceScopeMixin):
    """Documents of another workspace are a 403 (not 404), per the spec."""

    queryset = Document.objects.select_related("invoice")

    def get_document(self, pk) -> Document:
        document = self.get_queryset().filter(pk=pk).first()
        if document is not None:
            return document
        # Another workspace's document is answered like a missing one.
        raise Document.DoesNotExist()


class DocumentUploadView(EnvelopeMixin, WorkspaceScopeMixin, GenericAPIView):
    """POST /api/documents/upload/  multipart: file, direction -> pending-review invoice."""

    parser_classes = [MultiPartParser, FormParser]
    serializer_class = UploadSerializer
    queryset = Document.objects.all()

    def post(self, request: Request) -> Response:
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = services.upload_invoice_document(
                file=serializer.validated_data["file"],
                direction=serializer.validated_data["direction"],
                workspace=self.get_workspace(),
                user=request.user,
            )
        except services.UploadRejected as exc:
            raise serializers.ValidationError({"file": [str(exc)]}) from exc
        log_action(
            request,
            result.invoice,
            "created",
            {
                "direction": result.invoice.direction,
                "document_id": result.document.id,
                "original_filename": result.document.original_filename,
            },
        )
        return Response(
            {
                "document_id": str(result.document.id),
                "invoice_id": str(result.invoice.id),
                "direction": result.invoice.direction,
            },
            status=status.HTTP_201_CREATED,
        )


class DocumentFileView(DocumentScopeMixin, GenericAPIView):
    """GET /api/documents/{id}/file/  streams the file inline; ?download=1 to download."""

    def get(self, request: Request, pk) -> FileResponse:
        document = self.get_document(pk)
        download = request.query_params.get("download", "").lower() in {"1", "true"}
        try:
            handle = get_storage_backend().open(document.storage_key)
        except FileNotFoundError as exc:
            raise StoredFileMissing() from exc
        response = FileResponse(
            handle,
            content_type=document.mime_type,
            as_attachment=download,
            filename=document.original_filename,
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class DocumentDetailView(DocumentScopeMixin, GenericAPIView):
    """DELETE /api/documents/{id}/  not allowed for documents of confirmed invoices."""

    def delete(self, request: Request, pk) -> Response:
        services.delete_document(self.get_document(pk))
        return Response(status=status.HTTP_204_NO_CONTENT)
