"""File storage behind a swappable interface (ARCHITECTURE.md section 8).

Storage keys look like "{workspace_id}/{uuid}.{ext}" (or "{folder}/{workspace_id}/..."
for e.g. logos). The original filename is
never part of the key, and the extension comes from the server-validated MIME type.
"""

from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path
from typing import BinaryIO

from django.conf import settings
from django.utils.module_loading import import_string

FOLDER_RE = re.compile(r"^[a-z][a-z0-9_-]{0,30}$")  # e.g. "logos"; never user input

EXTENSION_BY_MIME = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


class StorageBackend:
    def save(
        self,
        file_obj: BinaryIO,
        filename: str,
        mime_type: str,
        *,
        workspace_id: str,
        folder: str = "",
    ) -> str:
        """Store the file and return its storage key. `filename` is the original name, kept
        only so backends can use it for metadata; it never becomes part of the key.
        `folder` (e.g. "logos") prefixes the key: logos/{workspace_id}/{uuid}.ext."""
        raise NotImplementedError

    def open(self, storage_key: str) -> BinaryIO:
        raise NotImplementedError

    def delete(self, storage_key: str) -> None:
        raise NotImplementedError

    def local_path(self, storage_key: str) -> Path:
        """A filesystem path to the file, for services that need one (e.g. extraction).
        Remote backends would download to a temp file here."""
        raise NotImplementedError


class LocalStorageBackend(StorageBackend):
    """Saves to UPLOAD_DIR/[{folder}/]{workspace_id}/{uuid}.ext. Never served statically."""

    def __init__(self, base_dir: str | Path | None = None) -> None:
        self.base_dir = Path(base_dir if base_dir is not None else settings.UPLOAD_DIR).resolve()

    def save(
        self,
        file_obj: BinaryIO,
        filename: str,
        mime_type: str,
        *,
        workspace_id: str,
        folder: str = "",
    ) -> str:
        ext = EXTENSION_BY_MIME.get(mime_type)
        if ext is None:
            raise ValueError(f"Unsupported MIME type: {mime_type!r}")
        if folder and not FOLDER_RE.match(folder):
            raise ValueError(f"Invalid storage folder: {folder!r}")
        workspace_part = str(uuid.UUID(str(workspace_id)))  # rejects anything that isn't a UUID
        prefix = f"{folder}/" if folder else ""
        storage_key = f"{prefix}{workspace_part}/{uuid.uuid4()}{ext}"
        path = self._path(storage_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as dest:
            shutil.copyfileobj(file_obj, dest)
        return storage_key

    def open(self, storage_key: str) -> BinaryIO:
        return self._path(storage_key).open("rb")

    def delete(self, storage_key: str) -> None:
        self._path(storage_key).unlink(missing_ok=True)

    def local_path(self, storage_key: str) -> Path:
        return self._path(storage_key)

    def _path(self, storage_key: str) -> Path:
        path = (self.base_dir / storage_key).resolve()
        if not path.is_relative_to(self.base_dir) or path == self.base_dir:
            raise ValueError("Invalid storage key.")
        return path


def get_storage_backend() -> StorageBackend:
    """The backend named in settings.STORAGE_BACKEND."""
    return import_string(settings.STORAGE_BACKEND)()
