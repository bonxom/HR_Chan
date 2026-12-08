"""Build production adapters from Settings without contacting any external service.

A feature whose configuration is missing gets ``None`` and answers 503 when used; the
API and worker still start, so ``/health`` and OpenAPI stay available.
"""

from pathlib import Path

from app.core.config import BACKEND_DIR, Settings
from app.core.exceptions import AppError
from app.integrations.antivirus.client import ClamAVScanner
from app.integrations.captcha.client import TurnstileVerifier
from app.integrations.google_workspace.client import FakeGoogleWorkspace, IGoogleWorkspace
from app.integrations.google_workspace.sqlite_fake import SqliteFakeGoogleWorkspace
from app.integrations.llm.capabilities import resolve_capability
from app.integrations.llm.openai_compatible import OpenAICompatibleScreeningLLM
from app.integrations.storage.encrypted_local import EncryptedLocalStorage


def build_screening_llm(settings: Settings, *, meter=None) -> OpenAICompatibleScreeningLLM | None:
    if settings.base_url is None or settings.api_key is None or settings.model is None:
        return None
    try:
        adapter = OpenAICompatibleScreeningLLM(
            settings.base_url,
            settings.api_key.get_secret_value(),
            settings.model,
            timeout=settings.llm_timeout_seconds,
            meter=meter,
            capability=resolve_capability(settings),
        )
        if meter is not None:
            meter.provider_key = adapter.provider_key
            meter.model = settings.model
            meter.capability = resolve_capability(settings)
        return adapter
    except ValueError:
        # Invalid optional configuration must not prevent API/worker startup.
        return None


def build_cv_storage(settings: Settings) -> EncryptedLocalStorage | None:
    # Chỉ nhận đường dẫn tuyệt đối: tránh vô tình ghi CV vào thư mục làm việc/public.
    if settings.cv_storage_dir is None or not Path(settings.cv_storage_dir).is_absolute():
        return None
    try:
        key = settings.require_cv_encryption_key()
    except AppError:
        return None
    return EncryptedLocalStorage(Path(settings.cv_storage_dir), key)


def build_captcha(settings: Settings) -> TurnstileVerifier | None:
    # Không có secret thì không có CAPTCHA: endpoint trả 503, không bao giờ bỏ qua kiểm tra.
    if settings.turnstile_secret_key is None:
        return None
    secret = settings.turnstile_secret_key.get_secret_value()
    if not secret:
        return None
    return TurnstileVerifier(
        secret,
        expected_hostname=settings.turnstile_expected_hostname,
        expected_action=settings.turnstile_expected_action,
        timeout=settings.captcha_timeout_seconds,
    )


def build_scanner(settings: Settings) -> ClamAVScanner:
    # Chỉ tạo đối tượng; không kết nối ClamAV lúc khởi động.
    return ClamAVScanner(
        settings.clamav_host, settings.clamav_port, timeout=settings.clamav_timeout_seconds
    )


def build_google_workspace(settings: Settings | None = None) -> IGoogleWorkspace:
    if settings is None:
        return FakeGoogleWorkspace()
    path = settings.fake_google_db_path
    if not path.is_absolute():
        path = BACKEND_DIR / path
    return SqliteFakeGoogleWorkspace(path)
