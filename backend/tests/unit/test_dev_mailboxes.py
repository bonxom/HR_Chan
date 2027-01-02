import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.modules.accounts.dev_fixtures import DEV_PERSONAS, dev_persona_email
from app.modules.accounts.rules import RuleViolation, ensure_company_email


def test_default_personas_keep_existing_addresses():
    settings = Settings(_env_file=None)
    assert [dev_persona_email(p, settings) for p in DEV_PERSONAS] == [p.email for p in DEV_PERSONAS]


def test_configured_mailbox_resolves_all_personas_without_changing_provisioning():
    settings = Settings(_env_file=None, dev_email_base="Demo.Owner@gmail.com")
    assert settings.email_provisioning_mode == "domain"
    assert [dev_persona_email(p, settings) for p in DEV_PERSONAS] == [
        f"demo.owner+{p.id}@gmail.com" for p in DEV_PERSONAS
    ]


@pytest.mark.parametrize("base", ["owner+tag@gmail.com", "owner@example.com", "invalid"])
def test_rejects_invalid_dev_mailbox(base):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, dev_email_base=base)


def test_admin_can_validate_fixed_dev_addresses_without_allowing_other_gmail():
    settings = Settings(
        _env_file=None, dev_email_base="demo.owner@gmail.com", dev_login_enabled=True
    )
    for persona in DEV_PERSONAS:
        address = dev_persona_email(persona, settings)
        assert ensure_company_email(address, settings) == address
    for address in ["other+hr@gmail.com", "demo.owner+unknown@gmail.com"]:
        with pytest.raises(RuleViolation):
            ensure_company_email(address, settings)
    with pytest.raises(RuleViolation):
        ensure_company_email(
            "demo.owner+hr@gmail.com", settings.model_copy(update={"dev_login_enabled": False})
        )
