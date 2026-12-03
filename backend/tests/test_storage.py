import io
import uuid

import pytest

from services.storage import LocalStorageBackend

WORKSPACE = str(uuid.uuid4())


@pytest.fixture
def storage(tmp_path):
    return LocalStorageBackend(base_dir=tmp_path)


def test_save_open_delete_round_trip(storage, tmp_path):
    key = storage.save(
        io.BytesIO(b"%PDF-1.4 data"), "invoice.pdf", "application/pdf", workspace_id=WORKSPACE
    )
    workspace_dir, filename = key.split("/")
    assert workspace_dir == WORKSPACE
    assert filename.endswith(".pdf")
    uuid.UUID(filename.removesuffix(".pdf"))  # the stored name is a UUID

    with storage.open(key) as fh:
        assert fh.read() == b"%PDF-1.4 data"

    storage.delete(key)
    assert not (tmp_path / key).exists()
    storage.delete(key)  # deleting twice is harmless


def test_original_filename_never_used_in_key(storage):
    key = storage.save(io.BytesIO(b"x"), "../../evil name.exe", "image/png", workspace_id=WORKSPACE)
    assert "evil" not in key and ".exe" not in key
    assert key.endswith(".png")


def test_keys_are_unique(storage):
    keys = {
        storage.save(io.BytesIO(b"x"), "a.jpg", "image/jpeg", workspace_id=WORKSPACE)
        for _ in range(5)
    }
    assert len(keys) == 5


def test_rejects_unsupported_mime(storage):
    with pytest.raises(ValueError):
        storage.save(io.BytesIO(b"x"), "a.exe", "application/x-msdownload", workspace_id=WORKSPACE)


def test_rejects_non_uuid_workspace(storage):
    with pytest.raises(ValueError):
        storage.save(io.BytesIO(b"x"), "a.pdf", "application/pdf", workspace_id="../other")


@pytest.mark.parametrize("key", ["../outside.pdf", "../../etc/passwd", "", "."])
def test_rejects_keys_outside_base_dir(storage, key):
    with pytest.raises(ValueError):
        storage.open(key)
    with pytest.raises(ValueError):
        storage.delete(key)
