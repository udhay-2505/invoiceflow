"""Workspace logo: validation, storage and streaming (Phase 11).

Stored through StorageBackend under logos/{workspace_id}/{uuid}.ext (the uploaded filename
never becomes part of the key). 2 MB max; JPEG, PNG or WebP, checked from the file's
bytes (python-magic; by extension where libmagic isn't installed, e.g. Railway) and decoded
with Pillow, whose detected format is the type stored, so a broken image can't reach a PDF.
"""

from __future__ import annotations

import logging
import os

from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.http import FileResponse
from PIL import Image, UnidentifiedImageError

from apps.documents.services import sniff_mime_type
from apps.workspaces.models import Workspace
from services.storage import get_storage_backend

logger = logging.getLogger(__name__)

MAX_LOGO_BYTES = 2 * 1024 * 1024  # 2097152
LOGO_MIME_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_LOGO_PIXELS = 4096  # per side
CONTENT_TYPE_BY_EXT = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
MIME_BY_PIL_FORMAT = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


class LogoRejected(ValueError):
    pass


def validate_logo(file: UploadedFile | None) -> str:
    """The sniffed MIME type, or LogoRejected with a user-facing message."""
    if file is None:
        raise LogoRejected("Choose an image file to upload.")
    if file.size > MAX_LOGO_BYTES:
        raise LogoRejected("The logo is larger than 2 MB. Use a smaller image.")
    if file.size == 0:
        raise LogoRejected("The file is empty.")
    mime = sniff_mime_type(file)
    if mime == "application/octet-stream":  # no libmagic (e.g. Railway): go by the extension
        ext = os.path.splitext(file.name or "")[1].lower()
        mime = CONTENT_TYPE_BY_EXT.get(ext, mime)
    if mime not in LOGO_MIME_TYPES:
        raise LogoRejected("Upload a JPG, PNG or WebP image.")
    try:
        with Image.open(file) as image:
            width, height = image.size
            image_format = image.format
            image.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise LogoRejected("This image couldn't be read. Try another file.") from exc
    finally:
        file.seek(0)
    # The decoded content decides: catches a non-JPG/PNG/WebP image with a matching
    # extension, and stores a misnamed file (a PNG called .jpg) under its real type.
    mime = MIME_BY_PIL_FORMAT.get(image_format or "")
    if mime is None:
        raise LogoRejected("Upload a JPG, PNG or WebP image.")
    if width > MAX_LOGO_PIXELS or height > MAX_LOGO_PIXELS:
        raise LogoRejected(f"Use an image up to {MAX_LOGO_PIXELS}×{MAX_LOGO_PIXELS} pixels.")
    return mime


def replace_logo(workspace: Workspace, file: UploadedFile, mime: str) -> Workspace:
    """Store the new logo, point the workspace at it, then delete the previous file.
    (Saving first means a failed upload never leaves the workspace without its old logo.)"""
    storage = get_storage_backend()
    key = storage.save(
        file, file.name or "logo", mime, workspace_id=str(workspace.id), folder="logos"
    )
    try:
        with transaction.atomic():
            ws = Workspace.objects.select_for_update().get(pk=workspace.pk)
            previous = ws.logo
            ws.logo = key
            ws.save(update_fields=["logo", "updated_at"])
    except Exception:
        storage.delete(key)
        raise
    if previous:
        _delete_quietly(previous)
    return ws


def remove_logo(workspace: Workspace) -> bool:
    """Clear the logo and delete its file. Returns whether there was one."""
    with transaction.atomic():
        ws = Workspace.objects.select_for_update().get(pk=workspace.pk)
        previous = ws.logo
        if not previous:
            return False
        ws.logo = ""
        ws.save(update_fields=["logo", "updated_at"])
    _delete_quietly(previous)
    return True


def _delete_quietly(key: str) -> None:
    try:
        get_storage_backend().delete(key)
    except (OSError, ValueError):
        logger.exception("Could not delete old logo %s", key)


def logo_response(workspace: Workspace) -> FileResponse | None:
    """Stream the logo, or None if there isn't one (or its file is missing)."""
    if not workspace.logo:
        return None
    try:
        handle = get_storage_backend().open(workspace.logo)
    except (OSError, ValueError):
        return None
    ext = "." + workspace.logo.rsplit(".", 1)[-1].lower()
    response = FileResponse(
        handle, content_type=CONTENT_TYPE_BY_EXT.get(ext, "application/octet-stream")
    )
    response["Cache-Control"] = "private, max-age=300"
    response["X-Content-Type-Options"] = "nosniff"
    return response
