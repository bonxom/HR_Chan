"""End-to-end integration tests against a live MinIO server (cgr.dev/chainguard/minio)."""

import os
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path

import pytest
from minio import Minio
from pydantic import SecretStr

from app import cli
from app.core.config import Settings
from app.integrations.storage.client import StorageIntegrityError, StorageKeyError
from app.integrations.storage.minio_storage import EncryptedMinioStorage

KEY = b"z" * 32
CV = b"%PDF-1.4 live minio cv of Nguyen Thi B, phone 0987654321"


def _minio_env() -> tuple[str, str, str, bool]:
    endpoint = os.getenv("TEST_MINIO_ENDPOINT")
    if not endpoint:
        pytest.skip("Set TEST_MINIO_ENDPOINT to run live MinIO integration tests")
    access_key = os.getenv("TEST_MINIO_ACCESS_KEY", "hr_chan_minio")
    secret_key = os.getenv("TEST_MINIO_SECRET_KEY", "local_dev_only_minio")
    secure = os.getenv("TEST_MINIO_SECURE", "false").lower() in {"1", "true", "yes"}
    return endpoint, access_key, secret_key, secure


@pytest.fixture
def live_minio_bucket():
    endpoint, access_key, secret_key, secure = _minio_env()
    bucket = f"hr-chan-test-{uuid.uuid4().hex[:12]}"
    raw_client = Minio(endpoint, access_key=access_key, secret_key=secret_key, secure=secure)
    try:
        yield endpoint, access_key, secret_key, secure, bucket, raw_client
    finally:
        if raw_client.bucket_exists(bucket):
            for obj in raw_client.list_objects(bucket, recursive=True):
                raw_client.remove_object(bucket, obj.object_name)
            raw_client.remove_bucket(bucket)


async def test_live_minio_encrypted_round_trip_tamper_stale_and_migration(
    live_minio_bucket, tmp_path: Path
) -> None:
    endpoint, access_key, secret_key, secure, bucket, raw_client = live_minio_bucket

    store = EncryptedMinioStorage.from_connection(
        endpoint=endpoint,
        access_key=access_key,
        secret_key=secret_key,
        bucket=bucket,
        key=KEY,
        secure=secure,
    )

    # 1. Lazy bucket creation + encrypted put/get
    key = await store.put(CV)
    assert raw_client.bucket_exists(bucket)
    assert await store.get(key) == CV

    # Raw object in MinIO must be encrypted HRCV1 ciphertext with no plaintext CV/PII
    resp = raw_client.get_object(bucket, key)
    try:
        raw_blob = resp.read()
    finally:
        resp.close()
        resp.release_conn()
    assert raw_blob.startswith(b"HRCV1")
    assert CV not in raw_blob and b"Nguyen Thi B" not in raw_blob

    # 2. Wrong key & tampered bytes fail with StorageIntegrityError
    wrong = EncryptedMinioStorage.from_connection(
        endpoint=endpoint,
        access_key=access_key,
        secret_key=secret_key,
        bucket=bucket,
        key=b"w" * 32,
        secure=secure,
    )
    with pytest.raises(StorageIntegrityError):
        await wrong.get(key)

    tampered = bytearray(raw_blob)
    tampered[-1] ^= 0xFF
    raw_client.put_object(bucket, key, BytesIO(bytes(tampered)), len(tampered))
    with pytest.raises(StorageIntegrityError):
        await store.get(key)

    # 3. Malformed keys rejected before network
    with pytest.raises(StorageKeyError):
        await store.get("../escape")

    # 4. Unrelated objects ignored by list_keys / stale_keys
    raw_client.put_object(bucket, "unrelated.pdf", BytesIO(b"keep"), 4)
    assert await store.list_keys() == [key]
    assert await store.stale_keys(datetime.now(UTC) + timedelta(minutes=5), 10) == [key]

    # 5. Idempotent delete
    await store.delete(key)
    await store.delete(key)
    assert await store.list_keys() == []

    # 6. CLI migrate-local-cvs copies valid local HRCV1 files to live MinIO idempotently
    migrated_key = secrets.token_urlsafe(32)
    (tmp_path / migrated_key).write_bytes(store.encrypt_blob(migrated_key, CV))
    settings = Settings(
        _env_file=None,
        minio_endpoint=endpoint,
        minio_access_key=SecretStr(access_key),
        minio_secret_key=SecretStr(secret_key),
        minio_bucket=bucket,
        minio_secure=secure,
        cv_encryption_key=SecretStr(KEY.decode()),
    )
    args = cli.build_parser().parse_args(["migrate-local-cvs", "--source", str(tmp_path)])
    code, payload = await cli.dispatch(args, settings)
    assert code == 0
    assert payload == {"status": "ok", "migrated": 1, "skipped": 0, "failed": 0}
    assert await store.get(migrated_key) == CV

    # Re-run is idempotent
    code2, payload2 = await cli.dispatch(args, settings)
    assert code2 == 0
    assert payload2 == {"status": "ok", "migrated": 0, "skipped": 1, "failed": 0}
