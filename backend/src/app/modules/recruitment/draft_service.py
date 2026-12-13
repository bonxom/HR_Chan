"""AI job draft for HR: brief -> provider JSON -> normalized draft. Nothing is stored.

``normalize_draft`` fixes what can be fixed safely (duplicate names, weights not summing
to 100, floor rules, over-long text) and rejects everything else, so the result always
passes the ``POST /jobs`` criteria rules.
"""

import logging
import math
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from pydantic import ValidationError

from app.core import clock
from app.core.adapters import field_error
from app.core.config import Settings
from app.core.exceptions import AppError
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import CallContext
from app.modules.applications.screening_contracts import ReasonCode
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.departments import repository as department_repository
from app.modules.recruitment.draft_schemas import (
    MAX_CRITERIA,
    MIN_CRITERIA,
    JobDraftIn,
    JobDraftOut,
    LlmJobDraft,
)
from app.modules.recruitment.schemas import (
    BENEFITS_MAX,
    CRITERION_DESCRIPTION_MAX,
    CRITERION_NAME_MAX,
    DESCRIPTION_MAX,
    REQUIREMENTS_MAX,
    CriterionIn,
)

logger = logging.getLogger(__name__)

DRAFT_LIMIT = LimitRule(max_attempts=20, window_seconds=3600)
DEFAULT_MANDATORY_FLOOR = Decimal("50")
INTERACTIVE_TIMEOUT_SECONDS = 60.0
_CENT = Decimal("0.01")


class JobDraftInvalid(Exception):
    """Provider output that cannot be turned into a valid draft."""


def _integer_weights(values: list[Decimal]) -> list[int]:
    """Scale to integers summing to exactly 100 (each at least 1), remainder to the largest."""
    total = sum(values)
    scaled = [max(1, math.floor(value * 100 / total)) for value in values]
    largest = max(range(len(values)), key=lambda index: (values[index], -index))
    scaled[largest] += 100 - sum(scaled)
    if scaled[largest] < 1:
        raise JobDraftInvalid
    return scaled


def normalize_draft(raw: dict, *, model: str) -> JobDraftOut:
    try:
        parsed = LlmJobDraft.model_validate(raw)
    except ValidationError:
        raise JobDraftInvalid from None

    seen: set[str] = set()
    rows = []
    for row in parsed.criteria:
        name = row.name[:CRITERION_NAME_MAX].strip()
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        rows.append((name, row))
    rows = rows[:MAX_CRITERIA]
    if len(rows) < MIN_CRITERIA:
        raise JobDraftInvalid

    weights = _integer_weights([row.weight for _, row in rows])
    criteria = []
    for (name, row), weight in zip(rows, weights, strict=True):
        values = dict(
            name=name,
            description=row.description[:CRITERION_DESCRIPTION_MAX].strip(),
            is_mandatory=row.is_mandatory,
            weight=Decimal(weight),
        )
        if row.is_mandatory:
            floor = DEFAULT_MANDATORY_FLOOR if row.min_score is None else row.min_score
            values["min_score"] = floor.quantize(_CENT, rounding=ROUND_HALF_UP)
        criteria.append(values)
    try:
        return JobDraftOut(
            description=parsed.description[:DESCRIPTION_MAX].strip(),
            requirements=parsed.requirements[:REQUIREMENTS_MAX].strip(),
            benefits=parsed.benefits[:BENEFITS_MAX].strip(),
            criteria=[CriterionIn(**values) for values in criteria],
            model=model,
        )
    except ValidationError:
        raise JobDraftInvalid from None


def _ai_error(message: str, status_code: int, code: str) -> AppError:
    return AppError(message, status_code=status_code, code=code)


class JobDraftService:
    def __init__(self, session, settings: Settings, llm) -> None:
        self.session = session
        self.settings = settings
        self.llm = llm

    async def draft(self, *, actor_id: UUID, payload: JobDraftIn) -> JobDraftOut:
        key = limiter_identifier(
            self.settings.require_limiter_secret(), "job-draft-account", str(actor_id)
        )
        decision = await consume(self.session, key, DRAFT_LIMIT, clock.utcnow())
        # Bộ đếm được commit ngay để lỗi ở bước sau vẫn tính lượt.
        await self.session.commit()
        if decision.blocked:
            raise AppError(
                "Bạn đã tạo quá nhiều bản nháp. Vui lòng thử lại sau ít phút.",
                status_code=429,
                code="rate_limited",
                headers={"Retry-After": str(decision.retry_after or 60)},
            )

        department = await department_repository.get_by_id(self.session, payload.department_id)
        if department is None or not department.is_active:
            raise field_error("department_id", "Phòng ban không tồn tại hoặc đã ngừng hoạt động")
        if self.llm is None:
            raise _ai_error(
                "Chức năng AI chưa được cấu hình. Vui lòng liên hệ quản trị viên.",
                503,
                "ai_not_configured",
            )

        brief = {
            "title": payload.title,
            "level": payload.level,
            "key_skills": payload.key_skills,
            "department": department.name,
            "work_mode": payload.work_mode,
            "notes": payload.notes,
        }
        timeout = min(self.settings.llm_timeout_seconds, INTERACTIVE_TIMEOUT_SECONDS)
        try:
            with ai_call_context(CallContext("API", actor_id)):
                raw = await self.llm.draft_job(brief, timeout=timeout)
                return normalize_draft(raw, model=getattr(self.llm, "model", "") or "")
        except ScreeningProviderError as exc:
            # Chỉ ghi mã lỗi đã liệt kê, không ghi nội dung yêu cầu hay phản hồi.
            logger.warning("Job draft provider failure (%s)", exc.reason.value)
            if exc.reason is ReasonCode.INVALID_AI_OUTPUT:
                raise self._invalid() from None
            raise _ai_error(
                "Dịch vụ AI tạm thời không phản hồi. Vui lòng thử lại sau.",
                503,
                "ai_unavailable",
            ) from None
        except JobDraftInvalid:
            logger.warning("Job draft output could not be normalized")
            raise self._invalid() from None

    @staticmethod
    def _invalid() -> AppError:
        return _ai_error(
            "AI trả về bản nháp không hợp lệ. Vui lòng thử lại hoặc chỉnh lại yêu cầu.",
            502,
            "ai_invalid_output",
        )
