"""Test-only in-memory MinIO client double speaking the exact minio.Minio subset."""

from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from typing import BinaryIO

from minio.error import S3Error


def _s3_error(code: str, message: str, resource: str = "") -> S3Error:
    return S3Error(
        code=code,
        message=message,
        resource=resource,
        request_id="test-req",
        host_id="test-host",
        response=None,  # type: ignore[arg-type]
    )


@dataclass
class FakeObjectMeta:
    object_name: str
    last_modified: datetime


class _FakeResponse:
    def __init__(self, data: bytes) -> None:
        self._data = data
        self.closed = False
        self.released = False

    def read(self) -> bytes:
        return self._data

    def close(self) -> None:
        self.closed = True

    def release_conn(self) -> None:
        self.released = True


class FakeMinioClient:
    """In-memory MinIO client for unit and non-MinIO integration tests."""

    def __init__(self, *, now_fn=None) -> None:
        self.buckets: dict[str, dict[str, tuple[bytes, datetime]]] = {}
        self.calls: list[tuple[str, str, str | None]] = []
        self._now_fn = now_fn or (lambda: datetime.now(UTC))
        self.fail_next: Exception | None = None

    def _check_fail(self) -> None:
        if self.fail_next is not None:
            exc = self.fail_next
            self.fail_next = None
            raise exc

    def bucket_exists(self, bucket_name: str) -> bool:
        self.calls.append(("bucket_exists", bucket_name, None))
        self._check_fail()
        return bucket_name in self.buckets

    def make_bucket(self, bucket_name: str) -> None:
        self.calls.append(("make_bucket", bucket_name, None))
        self._check_fail()
        if bucket_name in self.buckets:
            raise _s3_error("BucketAlreadyOwnedByYou", "Bucket already exists", bucket_name)
        self.buckets[bucket_name] = {}

    def put_object(
        self,
        bucket_name: str,
        object_name: str,
        data: BinaryIO,
        length: int,
        *,
        content_type: str = "application/octet-stream",
    ) -> None:
        self.calls.append(("put_object", bucket_name, object_name))
        self._check_fail()
        if bucket_name not in self.buckets:
            raise _s3_error("NoSuchBucket", "Bucket does not exist", bucket_name)
        raw = data.read(length)
        self.buckets[bucket_name][object_name] = (raw, self._now_fn())

    def get_object(self, bucket_name: str, object_name: str) -> _FakeResponse:
        self.calls.append(("get_object", bucket_name, object_name))
        self._check_fail()
        if bucket_name not in self.buckets:
            raise _s3_error("NoSuchBucket", "Bucket does not exist", bucket_name)
        entry = self.buckets[bucket_name].get(object_name)
        if entry is None:
            raise _s3_error("NoSuchKey", "Object does not exist", object_name)
        return _FakeResponse(entry[0])

    def remove_object(self, bucket_name: str, object_name: str) -> None:
        self.calls.append(("remove_object", bucket_name, object_name))
        self._check_fail()
        if bucket_name not in self.buckets:
            raise _s3_error("NoSuchBucket", "Bucket does not exist", bucket_name)
        self.buckets[bucket_name].pop(object_name, None)

    def list_objects(self, bucket_name: str, *, recursive: bool = False):
        self.calls.append(("list_objects", bucket_name, None))
        self._check_fail()
        if bucket_name not in self.buckets:
            raise _s3_error("NoSuchBucket", "Bucket does not exist", bucket_name)
        for name, (_data, mtime) in sorted(self.buckets[bucket_name].items()):
            yield FakeObjectMeta(object_name=name, last_modified=mtime)

    def stat_object(self, bucket_name: str, object_name: str) -> FakeObjectMeta:
        self.calls.append(("stat_object", bucket_name, object_name))
        self._check_fail()
        if bucket_name not in self.buckets:
            raise _s3_error("NoSuchBucket", "Bucket does not exist", bucket_name)
        entry = self.buckets[bucket_name].get(object_name)
        if entry is None:
            raise _s3_error("NoSuchKey", "Object does not exist", object_name)
        return FakeObjectMeta(object_name=object_name, last_modified=entry[1])

    def raw_objects(self, bucket_name: str) -> dict[str, bytes]:
        return {k: v[0] for k, v in self.buckets.get(bucket_name, {}).items()}

    def set_raw(
        self, bucket_name: str, object_name: str, data: bytes, *, mtime: datetime | None = None
    ) -> None:
        self.buckets.setdefault(bucket_name, {})[object_name] = (
            data,
            mtime or self._now_fn(),
        )


def bytes_io(data: bytes) -> BytesIO:
    return BytesIO(data)
