"""Unit tests for the migrate-local-cvs CLI command."""

import secrets
from pathlib import Path

import pytest
from fake_minio import FakeMinioClient
from pydantic import SecretStr

from app import cli
from app.core.config import Settings
from app.integrations.storage.minio_storage import EncryptedMinioStorage

KEY = b"m" * 32
BUCKET = "hr-chan-cvs"


def _settings(**overrides) -> Settings:
    values = {
        "minio_endpoint": "127.0.0.1:9100",
        "minio_access_key": SecretStr("hr_chan_minio"),
        "minio_secret_key": SecretStr("local_dev_only_minio"),
        "minio_bucket": BUCKET,
        "cv_encryption_key": SecretStr(KEY.decode()),
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


async def test_migrate_local_cvs_uploads_valid_blobs_idempotently_and_keeps_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeMinioClient()
    store = EncryptedMinioStorage(client=fake, bucket=BUCKET, key=KEY)
    monkeypatch.setattr(cli, "build_cv_storage", lambda _settings: store)

    # Seed 2 valid HRCV1 files, 1 corrupt file matching KEY_PATTERN, 1 unrelated file, 1 symlink
    k1 = secrets.token_urlsafe(32)
    k2 = secrets.token_urlsafe(32)
    k_bad = secrets.token_urlsafe(32)
    (tmp_path / k1).write_bytes(store.encrypt_blob(k1, b"%PDF-1.4 cv one"))
    (tmp_path / k2).write_bytes(store.encrypt_blob(k2, b"%PDF-1.4 cv two"))
    (tmp_path / k_bad).write_bytes(b"not-valid-hrcv1-bytes")
    (tmp_path / "README.txt").write_text("ignore me")
    symlink_target = tmp_path / "target.bin"
    symlink_target.write_bytes(b"secret")
    (tmp_path / secrets.token_urlsafe(32)).symlink_to(symlink_target)

    args = cli.build_parser().parse_args(["migrate-local-cvs", "--source", str(tmp_path)])
    code, payload = await cli.dispatch(args, _settings())

    assert code == 1  # non-zero because 1 corrupt file failed
    assert payload == {"status": "completed_with_errors", "migrated": 2, "skipped": 0, "failed": 1}
    assert await store.get(k1) == b"%PDF-1.4 cv one"
    assert await store.get(k2) == b"%PDF-1.4 cv two"
    assert k_bad not in fake.raw_objects(BUCKET)
    # Source files are preserved untouched
    assert (tmp_path / k1).exists()
    assert (tmp_path / k2).exists()

    # Remove corrupt file and re-run -> idempotent (2 skipped, 0 migrated, exit 0)
    (tmp_path / k_bad).unlink()
    code2, payload2 = await cli.dispatch(args, _settings())
    assert code2 == 0
    assert payload2 == {"status": "ok", "migrated": 0, "skipped": 2, "failed": 0}


async def test_migrate_local_cvs_fails_when_unconfigured_or_missing_source(
    tmp_path: Path,
) -> None:
    args = cli.build_parser().parse_args(["migrate-local-cvs", "--source", str(tmp_path)])
    code, payload = await cli.dispatch(args, _settings(minio_endpoint=None))
    assert code == 1
    assert payload["error_code"] == "storage_not_configured"

    missing = tmp_path / "does-not-exist"
    args_missing = cli.build_parser().parse_args(["migrate-local-cvs", "--source", str(missing)])
    code2, payload2 = await cli.dispatch(args_missing, _settings())
    assert code2 == 1
    assert payload2["error_code"] == "source_not_found"
