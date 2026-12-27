from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.v1.router import api_router
from app.core.body_limit import UploadBodyLimitMiddleware
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.integrations.email.client import EmailClient, build_email_client
from app.integrations.email.service import build_email_service
from app.integrations.factories import (
    build_captcha,
    build_cv_storage,
    build_embedding_client,
    build_google_workspace,
    build_probation_storage,
    build_scanner,
    build_screening_llm,
)
from app.modules.ai_usage.metering import MeteringService
from app.modules.ai_usage.service import AiUsageAdminService
from app.modules.notifications.seeds import (
    ensure_email_templates,
    ensure_email_templates_status,
)

_UNSET = object()
# Tests replace ``app.main.ensure_email_templates`` with a no-op; when the module-level
# name is still the real function, startup/readiness use the status-returning variant.
_REAL_ENSURE_TEMPLATES = ensure_email_templates


async def _check_templates(session_factory) -> bool:
    if ensure_email_templates is not _REAL_ENSURE_TEMPLATES:
        await ensure_email_templates(session_factory)
        return True
    ok, _inserted = await ensure_email_templates_status(session_factory)
    return ok


def create_app(
    settings: Settings | None = None,
    email_client: EmailClient | None = None,
    *,
    email_service=None,
    storage=None,
    probation_storage=None,
    scanner=None,
    captcha=None,
    google_workspace=None,
    screening_llm=_UNSET,
    embedding_client=_UNSET,
) -> FastAPI:
    """Build the API. The keyword adapters are injection points used by tests only."""
    config = settings or get_settings()
    if "*" in config.cors_origins:
        raise ValueError("CORS origins must be explicit when credentialed requests are enabled")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(config.log_level)
        engine = create_async_engine(str(config.database_url), pool_pre_ping=True)
        app.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
        app.state.settings = config
        app.state.ai_usage_meter = MeteringService(app.state.session_factory)
        app.state.ai_usage_admin_service = AiUsageAdminService(app.state.session_factory)
        app.state.email_client = email_client or build_email_client(config)
        # Adapter chỉ được dựng, không kết nối dịch vụ ngoài lúc khởi động.
        app.state.email_service = email_service or build_email_service(config)
        app.state.cv_storage = storage if storage is not None else build_cv_storage(config)
        app.state.probation_storage = (
            probation_storage if probation_storage is not None else build_probation_storage(config)
        )
        app.state.scanner = scanner if scanner is not None else build_scanner(config)
        app.state.captcha = captcha if captcha is not None else build_captcha(config)
        app.state.google_workspace = (
            google_workspace if google_workspace is not None else build_google_workspace(config)
        )
        # LLM chỉ dùng cho sinh nháp JD trong API; None nghĩa là chưa cấu hình AI.
        app.state.screening_llm = (
            build_screening_llm(config, meter=app.state.ai_usage_meter)
            if screening_llm is _UNSET
            else screening_llm
        )
        # Embedding cho gợi ý việc làm; None nghĩa là trang gợi ý chỉ hiện tin đang mở.
        app.state.embedding_client = (
            build_embedding_client(config, meter=app.state.ai_usage_meter)
            if embedding_client is _UNSET
            else embedding_client
        )
        # Thêm mẫu email còn thiếu sau khi triển khai bản mới (không ghi đè mẫu đã sửa).
        app.state.templates_ready = await _check_templates(app.state.session_factory)
        try:
            yield
        finally:
            if app.state.screening_llm is not None:
                await app.state.screening_llm.aclose()
            if app.state.embedding_client is not None:
                await app.state.embedding_client.aclose()
            await engine.dispose()

    app = FastAPI(title=config.app_name, version="0.1.0", lifespan=lifespan)
    # Thêm trước CORS để phản hồi 413 vẫn có header CORS.
    app.add_middleware(UploadBodyLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
        expose_headers=["Content-Disposition"],
    )
    register_exception_handlers(app)
    app.include_router(api_router, prefix="/api/v1")
    from app.modules.applications.review_router import router as review_router

    app.include_router(review_router, prefix="/api")

    @app.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        # Liveness: no database, MinIO, ClamAV, or AI provider calls.
        return {"status": "ok"}

    @app.get("/ready", tags=["health"])
    async def ready(request: Request) -> JSONResponse:
        db_ok = False
        try:
            async with request.app.state.session_factory() as session:
                await session.execute(text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False

        templates_ok = bool(getattr(request.app.state, "templates_ready", False))
        if not templates_ok:
            # Startup seeding may have failed while the database was still coming up.
            templates_ok = await _check_templates(request.app.state.session_factory)

        if db_ok and templates_ok:
            return JSONResponse({"status": "ready"})
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "checks": {"database": db_ok, "email_templates": templates_ok},
            },
        )

    return app


app = create_app()
