"""Request access to injected external adapters (email, CV store, scanner, CAPTCHA).

``create_app`` stores them on ``app.state``; production builds them from Settings and
tests inject controlled fakes. A missing adapter (feature not configured) answers 503
when the feature is used, never at startup, so ``/health`` and OpenAPI stay available.
"""

from fastapi import Request
from fastapi.exceptions import RequestValidationError

from app.core.exceptions import AppError

UNAVAILABLE_MESSAGE = "Chức năng nộp hồ sơ tạm thời chưa sẵn sàng. Vui lòng thử lại sau."


def _state(request: Request, name: str):
    value = getattr(request.app.state, name, None)
    if value is None:
        raise AppError(UNAVAILABLE_MESSAGE, status_code=503, code="application_unavailable")
    return value


def get_email_service(request: Request):
    return _state(request, "email_service")


def get_cv_storage(request: Request):
    return _state(request, "cv_storage")


def get_scanner(request: Request):
    return _state(request, "scanner")


FILES_UNAVAILABLE_MESSAGE = "Chức năng tệp thử việc tạm thời chưa sẵn sàng. Vui lòng thử lại sau."


def _files_state(request: Request, name: str):
    value = getattr(request.app.state, name, None)
    if value is None:
        raise AppError(FILES_UNAVAILABLE_MESSAGE, status_code=503, code="files_unavailable")
    return value


def get_probation_storage(request: Request):
    return _files_state(request, "probation_storage")


def get_probation_scanner(request: Request):
    return _files_state(request, "scanner")


def get_captcha(request: Request):
    value = getattr(request.app.state, "captcha", None)
    if value is None:
        raise AppError(
            "Không kiểm tra được CAPTCHA lúc này. Vui lòng thử lại sau.",
            status_code=503,
            code="captcha_unavailable",
        )
    return value


def get_llm(request: Request):
    """The optional LLM; ``None`` lets AI features answer ``ai_not_configured``."""
    return getattr(request.app.state, "screening_llm", None)


get_job_draft_llm = get_llm


def get_embedding_client(request: Request):
    """The optional embedding client; ``None`` makes job matching fall back to open jobs."""
    return getattr(request.app.state, "embedding_client", None)


def get_ai_usage_admin_service(request: Request):
    return request.app.state.ai_usage_admin_service


def get_ai_usage_reporting_service(request: Request):
    from app.modules.ai_usage.reporting import AiUsageReportingService

    return AiUsageReportingService(
        request.app.state.session_factory, request.app.state.ai_usage_meter
    )


def field_error(field: str, message: str) -> RequestValidationError:
    """422 in FastAPI's default shape, with the field last in ``loc`` and a Vietnamese msg.

    The submitted value is never echoed back.
    """
    return field_errors({field: message})


def field_errors(errors: dict[str, str]) -> RequestValidationError:
    return RequestValidationError(
        [
            {"type": "value_error", "loc": ("body", field), "msg": message, "input": None}
            for field, message in errors.items()
        ]
    )
