"""Build production adapters from Settings without contacting any external service.

A feature whose configuration is missing gets ``None`` and answers 503 when used; the
API and worker still start, so ``/health`` and OpenAPI stay available.
"""

from app.core.config import BACKEND_DIR, Settings
from app.core.exceptions import AppError
from app.integrations.antivirus.client import ClamAVScanner
from app.integrations.captcha.client import TurnstileVerifier
from app.integrations.embeddings.openai_compatible import OpenAICompatibleEmbeddingClient
from app.integrations.google_workspace.client import IGoogleWorkspace
from app.integrations.google_workspace.mcp_client import GoogleMcpClient
from app.integrations.google_workspace.mcp_workspace import McpGoogleWorkspace
from app.integrations.google_workspace.sqlite_fake import SqliteFakeGoogleWorkspace
from app.integrations.llm.openai_compatible import OpenAICompatibleScreeningLLM
from app.integrations.storage.minio_storage import EncryptedMinioStorage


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
        )
        if meter is not None:
            meter.provider_key = adapter.provider_key
            meter.model = settings.model
            meter.capability = adapter._capability
            meter.capability_loader = adapter.refresh_capability
        return adapter
    except ValueError:
        # Invalid optional configuration must not prevent API/worker startup.
        return None


def build_embedding_client(
    settings: Settings, *, meter=None
) -> OpenAICompatibleEmbeddingClient | None:
    base_url = settings.embedding_base_url or settings.base_url
    api_key = settings.embedding_api_key or settings.api_key
    if base_url is None or api_key is None or settings.embedding_model is None:
        return None
    try:
        return OpenAICompatibleEmbeddingClient(
            base_url,
            api_key.get_secret_value(),
            settings.embedding_model,
            timeout=settings.embedding_timeout_seconds,
            max_input_tokens=settings.embedding_max_input_tokens,
            meter=meter,
        )
    except ValueError:
        return None


def build_probation_storage(settings: Settings) -> EncryptedMinioStorage | None:
    """Encrypted store for probation task/submission files, in its own bucket."""
    if settings.minio_bucket is None:
        return None
    bucket = settings.minio_probation_bucket or f"{settings.minio_bucket}-probation"
    if bucket.strip().lower() == settings.minio_bucket.strip().lower():
        raise ValueError("MINIO_PROBATION_BUCKET must be different from MINIO_BUCKET")
    return build_cv_storage(settings, bucket=bucket)


def build_cv_storage(
    settings: Settings, *, bucket: str | None = None
) -> EncryptedMinioStorage | None:
    # Thiếu bất kỳ tham số MinIO hoặc khóa mã hóa nào thì trả None (fail-closed 503 khi dùng).
    if (
        settings.minio_endpoint is None
        or settings.minio_access_key is None
        or settings.minio_secret_key is None
        or settings.minio_bucket is None
    ):
        return None
    try:
        key = settings.require_cv_encryption_key()
        return EncryptedMinioStorage.from_connection(
            endpoint=settings.minio_endpoint,
            access_key=settings.minio_access_key.get_secret_value(),
            secret_key=settings.minio_secret_key.get_secret_value(),
            bucket=bucket or settings.minio_bucket,
            key=key,
            secure=settings.minio_secure,
            timeout=settings.minio_timeout_seconds,
        )
    except (AppError, ValueError):
        return None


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
    from app.integrations.google_workspace.client import DisabledGoogleWorkspace
    from app.integrations.google_workspace.google_api import GoogleCalendarWorkspace

    if settings is None:
        return DisabledGoogleWorkspace()
    provider = settings.calendar_provider
    if (
        "calendar_provider" not in settings.model_fields_set
        and settings.google_calendar_configured()
    ):
        provider = "mcp"
    if provider == "disabled":
        return DisabledGoogleWorkspace()
    if provider == "mcp":
        if not settings.google_calendar_configured():
            return DisabledGoogleWorkspace()
        return McpGoogleWorkspace(
            GoogleMcpClient(
                settings.google_calendar_mcp_url,
                settings.google_oauth_client_id,
                settings.google_oauth_client_secret.get_secret_value(),
                settings.google_oauth_refresh_token.get_secret_value(),
                timeout=settings.google_calendar_timeout_seconds,
            )
        )
    if settings.calendar_provider == "google":
        if not all(
            (
                settings.google_client_id,
                settings.google_client_secret,
                settings.google_refresh_token,
                settings.google_calendar_id,
            )
        ):
            return DisabledGoogleWorkspace()
        if settings.google_calendar_id == "primary":
            return DisabledGoogleWorkspace()
        return GoogleCalendarWorkspace(settings)
    path = settings.fake_google_db_path
    if not path.is_absolute():
        path = BACKEND_DIR / path
    return SqliteFakeGoogleWorkspace(path)
