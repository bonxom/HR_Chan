import pytest

from app.core.config import Settings
from app.modules.accounts.rules import RuleViolation, company_alias, ensure_company_email


def test_alias_policy_preserves_distinct_identities():
    settings = Settings(
        _env_file=None,
        email_provisioning_mode="gmail-alias",
        company_email_base="company@gmail.com",
    )
    for tag in ("admin", "nv001", "nv002"):
        assert (
            ensure_company_email(company_alias(settings, tag), settings)
            == f"company+{tag}@gmail.com"
        )
    for email in (
        "company@gmail.com",
        "other+admin@gmail.com",
        "company+admin@gmail.com.example.org",
        "company++admin@gmail.com",
    ):
        with pytest.raises(RuleViolation):
            ensure_company_email(email, settings)


def test_password_otp_binding_distinguishes_aliases():
    from app.core.otp.crypto import hash_code, verify_code

    binding = {"code": "012345", "purpose": "RESET_PASSWORD", "email": "company+nv001@gmail.com"}
    secret = b"unit-test-only"
    stored = hash_code(secret, **binding)
    assert verify_code(secret, stored, **binding)
    assert not verify_code(secret, stored, **(binding | {"email": "company+nv002@gmail.com"}))
