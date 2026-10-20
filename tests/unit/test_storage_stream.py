import io
from types import SimpleNamespace
import pytest
from app.media.storage import Storage
from app.config import Settings
from app.errors import AppError


class UnderlyingHTTPResponse:
    """Mimics botocore context manager returning a raw HTTPResponse, not StreamingBody."""

    def __init__(self):
        self.value = io.BytesIO(b"actual-stream-bytes")

    def __enter__(self):
        return self.value

    def __exit__(self, *args):
        self.value.close()


def test_s3_download_works_with_underlying_http_stream(tmp_path):
    storage = Storage.__new__(Storage)
    storage.config = Settings(_env_file=None)
    storage.bucket = "synthetic-test"

    class Client:
        def get_object(self, **kwargs):
            return {"Body": UnderlyingHTTPResponse()}

    storage.client = Client()
    path = tmp_path / "download"
    assert storage.download("test", path) == 19
    assert path.read_bytes() == b"actual-stream-bytes"


def test_partial_delete_errors_are_not_a_success_and_can_be_retried():
    storage = Storage.__new__(Storage)
    storage.bucket = "synthetic-test"
    remaining = {"test-prefix/a", "test-prefix/b"}
    attempts = []

    def delete_objects(**kwargs):
        attempts.append(kwargs)
        if len(attempts) == 1:
            remaining.remove("test-prefix/a")
            return {"Errors": [{"Key": "test-prefix/b", "Code": "InternalError"}]}
        remaining.clear()
        return {}

    storage.client = SimpleNamespace(
        get_paginator=lambda _: SimpleNamespace(
            paginate=lambda **_: [{"Contents": [{"Key": k} for k in sorted(remaining)]}]
        ),
        delete_objects=delete_objects,
    )
    with pytest.raises(AppError, match="STORAGE_DELETE_FAILED") as error:
        storage.delete_prefix("test-prefix/")
    assert error.value.retryable and error.value.status == 502
    assert remaining == {"test-prefix/b"}
    storage.delete_prefix("test-prefix/")
    assert not remaining
    assert attempts[1]["Delete"]["Objects"] == [{"Key": "test-prefix/b"}]
    storage.delete_prefix("test-prefix/")
    assert len(attempts) == 2
