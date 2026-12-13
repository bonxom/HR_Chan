"""Encrypted MinIO object store for private CVs (HRCV1 / AES-256-GCM).

* Keys are random (``secrets.token_urlsafe``), never derived from the file name or the
  candidate; only ``[A-Za-z0-9_-]{32,100}`` is accepted before any MinIO call.
* Each object is AES-256-GCM encrypted in the backend with a fresh 96-bit nonce and the
  storage key as associated data (``HRCV1`` wire format), derived via HKDF-SHA256 from
  ``CV_ENCRYPTION_KEY``. Swapping objects across keys or flipping bytes is detected.
* No network call happens at construction time; the target bucket is created lazily on
  first write so ``/health`` stays independent of MinIO availability.
"""

import asyncio
import os
import re
import secrets
import threading
from datetime import UTC, datetime
from io import BytesIO
from typing import Any, BinaryIO, Protocol

import urllib3
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from minio import Minio
from minio.error import S3Error

from app.integrations.storage.client import (
    StorageError,
    StorageIntegrityError,
    StorageKeyError,
)

__all__ = [
    "EncryptedMinioStorage",
    "KEY_PATTERN",
    "S3BucketClient",
    "StorageError",
    "StorageIntegrityError",
    "StorageKeyError",
]

KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,100}")
BUCKET_PATTERN = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_NONCE_BYTES = 12
_MAGIC = b"HRCV1"
_KDF_INFO = b"hr-chan cv storage v1"
MIN_KEY_BYTES = 32
_MISSING_CODES = frozenset({"NoSuchKey", "NoSuchBucket", "NoSuchObject"})
_BUCKET_EXISTS_CODES = frozenset({"BucketAlreadyOwnedByYou", "BucketAlreadyExists"})


class S3BucketClient(Protocol):
    def bucket_exists(self, bucket_name: str) -> bool: ...

    def make_bucket(self, bucket_name: str) -> None: ...

    def put_object(
        self,
        bucket_name: str,
        object_name: str,
        data: BinaryIO,
        length: int,
        *,
        content_type: str = ...,
    ) -> Any: ...

    def get_object(self, bucket_name: str, object_name: str) -> Any: ...

    def remove_object(self, bucket_name: str, object_name: str) -> None: ...

    def list_objects(self, bucket_name: str, *, recursive: bool = ...) -> Any: ...

    def stat_object(self, bucket_name: str, object_name: str) -> Any: ...


def validate_endpoint(endpoint: str) -> str:
    cleaned = endpoint.strip()
    if not cleaned or "://" in cleaned or "/" in cleaned or any(ch.isspace() for ch in cleaned):
        raise ValueError("MinIO endpoint must be host[:port] without URL scheme or path")
    return cleaned


class EncryptedMinioStorage:
    def __init__(self, *, client: S3BucketClient, bucket: str, key: bytes) -> None:
        if len(key) < MIN_KEY_BYTES:
            raise ValueError("CV storage key must be at least 32 bytes")
        if not BUCKET_PATTERN.fullmatch(bucket):
            raise ValueError("Invalid MinIO bucket name")
        self._client = client
        self._bucket = bucket
        self._aead = AESGCM(
            HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_KDF_INFO).derive(key)
        )
        self._bucket_ready = False
        self._bucket_lock = threading.Lock()

    @classmethod
    def from_connection(
        cls,
        *,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        key: bytes,
        secure: bool = False,
        timeout: float = 10.0,
    ) -> "EncryptedMinioStorage":
        host = validate_endpoint(endpoint)
        if not access_key.strip() or not secret_key.strip():
            raise ValueError("MinIO credentials must not be blank")
        http_client = urllib3.PoolManager(
            timeout=urllib3.Timeout(connect=timeout, read=timeout),
            retries=False,
        )
        client = Minio(
            host,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
            http_client=http_client,
        )
        return cls(client=client, bucket=bucket, key=key)

    # ---- crypto & validation -----------------------------------------------------------

    @staticmethod
    def _validate_key(key: str) -> str:
        if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
            raise StorageKeyError("Invalid storage key")
        return key

    def encrypt_blob(self, key: str, plaintext: bytes) -> bytes:
        self._validate_key(key)
        nonce = os.urandom(_NONCE_BYTES)
        return _MAGIC + nonce + self._aead.encrypt(nonce, plaintext, key.encode())

    def decrypt_blob(self, key: str, blob: bytes) -> bytes:
        self._validate_key(key)
        if not blob.startswith(_MAGIC) or len(blob) < len(_MAGIC) + _NONCE_BYTES + 16:
            raise StorageIntegrityError("Stored object is corrupt")
        nonce = blob[len(_MAGIC) : len(_MAGIC) + _NONCE_BYTES]
        ciphertext = blob[len(_MAGIC) + _NONCE_BYTES :]
        try:
            return self._aead.decrypt(nonce, ciphertext, key.encode())
        except InvalidTag:
            raise StorageIntegrityError("Stored object failed authentication") from None

    # ---- synchronous MinIO operations (offloaded via asyncio.to_thread) ----------------

    def _ensure_bucket(self) -> None:
        if self._bucket_ready:
            return
        with self._bucket_lock:
            if self._bucket_ready:
                return
            try:
                if not self._client.bucket_exists(self._bucket):
                    try:
                        self._client.make_bucket(self._bucket)
                    except S3Error as exc:
                        if exc.code not in _BUCKET_EXISTS_CODES:
                            raise
                self._bucket_ready = True
            except S3Error as exc:
                raise StorageError("Object storage unavailable") from exc
            except (urllib3.exceptions.HTTPError, OSError) as exc:
                raise StorageError("Object storage unavailable") from exc

    def _upload_blob(self, key: str, blob: bytes) -> None:
        self._ensure_bucket()
        try:
            self._client.put_object(
                self._bucket,
                key,
                BytesIO(blob),
                len(blob),
                content_type="application/octet-stream",
            )
        except (S3Error, urllib3.exceptions.HTTPError, OSError) as exc:
            raise StorageError("Object storage unavailable") from exc

    def _write(self, key: str, data: bytes) -> None:
        blob = self.encrypt_blob(key, data)
        self._upload_blob(key, blob)

    def _read(self, key: str) -> bytes:
        response = None
        try:
            response = self._client.get_object(self._bucket, key)
            blob = response.read()
        except S3Error as exc:
            if exc.code in _MISSING_CODES:
                raise StorageIntegrityError("Stored object is missing") from None
            raise StorageError("Object storage unavailable") from exc
        except (urllib3.exceptions.HTTPError, OSError) as exc:
            raise StorageError("Object storage unavailable") from exc
        finally:
            if response is not None:
                try:
                    response.close()
                finally:
                    response.release_conn()
        return self.decrypt_blob(key, blob)

    def _remove(self, key: str) -> None:
        try:
            self._client.remove_object(self._bucket, key)
        except S3Error as exc:
            if exc.code in _MISSING_CODES:
                return
            raise StorageError("Object storage unavailable") from exc
        except (urllib3.exceptions.HTTPError, OSError) as exc:
            raise StorageError("Object storage unavailable") from exc

    def _exists(self, key: str) -> bool:
        try:
            self._client.stat_object(self._bucket, key)
            return True
        except S3Error as exc:
            if exc.code in _MISSING_CODES:
                return False
            raise StorageError("Object storage unavailable") from exc
        except (urllib3.exceptions.HTTPError, OSError) as exc:
            raise StorageError("Object storage unavailable") from exc

    def _list_entries(self) -> list[tuple[str, datetime | None]]:
        try:
            objects = self._client.list_objects(self._bucket, recursive=False)
            entries: list[tuple[str, datetime | None]] = []
            for obj in objects:
                name = getattr(obj, "object_name", None)
                if isinstance(name, str) and KEY_PATTERN.fullmatch(name):
                    entries.append((name, getattr(obj, "last_modified", None)))
            return entries
        except S3Error as exc:
            if exc.code == "NoSuchBucket":
                return []
            raise StorageError("Object storage unavailable") from exc
        except (urllib3.exceptions.HTTPError, OSError) as exc:
            raise StorageError("Object storage unavailable") from exc

    def _stale(self, older_than: datetime, limit: int) -> list[str]:
        cutoff = (
            older_than.astimezone(UTC)
            if older_than.tzinfo is not None
            else older_than.replace(tzinfo=UTC)
        )
        stale: list[str] = []
        for name, mtime in self._list_entries():
            if mtime is None:
                continue
            obj_time = (
                mtime.astimezone(UTC) if mtime.tzinfo is not None else mtime.replace(tzinfo=UTC)
            )
            if obj_time < cutoff:
                stale.append(name)
                if len(stale) >= limit:
                    break
        return stale

    # ---- public async API --------------------------------------------------------------

    async def put(self, data: bytes) -> str:
        key = secrets.token_urlsafe(32)  # 43 URL-safe random characters
        await asyncio.to_thread(self._write, key, data)
        return key

    async def get(self, key: str) -> bytes:
        self._validate_key(key)
        return await asyncio.to_thread(self._read, key)

    async def delete(self, key: str) -> None:
        self._validate_key(key)
        await asyncio.to_thread(self._remove, key)

    async def exists(self, key: str) -> bool:
        self._validate_key(key)
        return await asyncio.to_thread(self._exists, key)

    async def put_raw(self, key: str, blob: bytes) -> None:
        """Verify an existing HRCV1 ciphertext blob with our key, then upload it unchanged."""
        self.decrypt_blob(key, blob)
        await asyncio.to_thread(self._upload_blob, key, blob)

    async def list_keys(self) -> list[str]:
        """Keys of objects owned by this store (for orphan cleanup)."""
        entries = await asyncio.to_thread(self._list_entries)
        return [name for name, _ in entries]

    async def stale_keys(self, older_than: datetime, limit: int) -> list[str]:
        """Own keys whose object was last modified before ``older_than`` (orphan sweep)."""
        return await asyncio.to_thread(self._stale, older_than, limit)
