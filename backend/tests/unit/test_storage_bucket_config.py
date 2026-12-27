import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.integrations.factories import build_probation_storage


def test_settings_rejects_identical_cv_and_probation_buckets() -> None:
    with pytest.raises(ValidationError, match="MINIO_PROBATION_BUCKET"):
        Settings(
            _env_file=None,
            minio_bucket="hr-chan-cvs",
            minio_probation_bucket="HR-CHAN-CVS",
        )


def test_settings_allows_distinct_or_default_probation_bucket() -> None:
    defaulted = Settings(_env_file=None, minio_bucket="hr-chan-cvs")
    assert defaulted.minio_probation_bucket is None

    distinct = Settings(
        _env_file=None,
        minio_bucket="hr-chan-cvs",
        minio_probation_bucket="hr-chan-probation",
    )
    assert distinct.minio_probation_bucket == "hr-chan-probation"


def test_build_probation_storage_rejects_same_bucket_even_if_mutated() -> None:
    settings = Settings(_env_file=None, minio_bucket="hr-chan-cvs")
    object.__setattr__(settings, "minio_probation_bucket", "hr-chan-cvs")
    with pytest.raises(ValueError, match="MINIO_PROBATION_BUCKET"):
        build_probation_storage(settings)
