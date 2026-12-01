"""Interview question agent: personalized questions for the assigned interviewer.

The provider receives the parsed CV, the job text and the weak criteria only. The
candidate's name, email and phone are never sent, and free text is scrubbed of contact
details and the name. Company and school names are kept so questions stay concrete.
"""

import logging
import re
import unicodedata

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from app.core import clock
from app.core.config import Settings
from app.core.exceptions import AppError
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.applications.screening_contracts import AiResult, ReasonCode
from app.modules.applications.screening_repository import cached_profile
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.candidates.models import CvSubmission
from app.modules.interviews.models import InterviewPrep, InterviewStatus
from app.modules.interviews.prep_schemas import (
    CRITERION_MAX,
    GROUP_MAX,
    GROUPS,
    LOOK_FOR_MAX,
    QUESTION_MAX,
    LlmPrepQuestions,
    PrepQuestion,
    PrepQuestions,
)

logger = logging.getLogger(__name__)

PREP_LIMIT = LimitRule(max_attempts=10, window_seconds=3600)
INTERACTIVE_TIMEOUT_SECONDS = 60.0
CLOSED_STATUSES = frozenset({InterviewStatus.CANCELLED, InterviewStatus.COMPLETED})
WEAK_SCORE = 60
FOCUS_MAX = 10
NAME_TOKEN = "[ứng viên]"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"(?i)\b(?:https?://|www\.)\S+")
_PHONE = re.compile(r"(?<!\w)\+?\d[\d\s.\-()]{6,}\d(?!\w)")


class PrepInvalid(Exception):
    """Provider output that cannot be turned into a valid question set."""


def _fold_char(char: str) -> str:
    if char in "đĐ":
        return "d"
    return unicodedata.normalize("NFD", char)[0].lower()


def _fold(text: str) -> str:
    """Lower-case, mark-free copy with exactly one character per input character."""
    return "".join(_fold_char(char) for char in text)


def _replace_spans(text: str, spans: list[tuple[int, int]], token: str) -> str:
    if not spans:
        return text
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    parts, cursor = [], 0
    for start, end in merged:
        parts.append(text[cursor:start])
        parts.append(token)
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)


def _scrub_name(text: str, name: str) -> str:
    parts = [_fold(part) for part in name.split() if len(part) >= 2]
    if not parts:
        return text
    folded = _fold(text)
    spans = []
    # Họ tên đầy đủ và mọi chuỗi liền nhau từ hai phần tên trở lên, không phân biệt dấu.
    for size in range(len(parts), 1, -1):
        for start in range(len(parts) - size + 1):
            run = r"\s+".join(re.escape(part) for part in parts[start : start + size])
            spans += [m.span() for m in re.finditer(rf"(?<!\w){run}(?!\w)", folded)]
    # Tên gọi đứng riêng chỉ bị xoá khi viết hoa: âm tiết tên cũng là từ thường ("an toàn").
    given = parts[-1]
    for match in re.finditer(rf"(?<!\w){re.escape(given)}(?!\w)", folded):
        if text[match.start()].isupper():
            spans.append(match.span())
    return _replace_spans(text, spans, NAME_TOKEN)


def _scrub_phones(text: str) -> str:
    def replace(match: re.Match) -> str:
        digits = sum(char.isdigit() for char in match.group())
        return "[số điện thoại]" if 9 <= digits <= 15 else match.group()

    return _PHONE.sub(replace, text)


def scrub_pii(text: str, pii: list[str]) -> str:
    """Remove the candidate's name, emails, phone numbers and links from free text."""
    text = unicodedata.normalize("NFC", text)
    for value in pii:
        value = unicodedata.normalize("NFC", value or "").strip()
        if not value:
            continue
        if "@" in value or any(char.isdigit() for char in value):
            text = text.replace(value, "[liên hệ]")
        else:
            text = _scrub_name(text, value)
    text = _URL.sub("[liên kết]", text)
    text = _EMAIL.sub("[email]", text)
    return _scrub_phones(text)


def _scrub_tree(value, pii: list[str]):
    if isinstance(value, str):
        return scrub_pii(value, pii)
    if isinstance(value, list):
        return [_scrub_tree(item, pii) for item in value]
    if isinstance(value, dict):
        return {key: _scrub_tree(item, pii) for key, item in value.items()}
    return value


def _ai_result(data: object) -> AiResult | None:
    if not isinstance(data, dict):
        return None
    try:
        return AiResult.model_validate(data)
    except ValidationError:
        return None


def build_prep_context(*, job: dict, parsed_data: object, ai_result: object, pii: list[str]):
    """Data envelope for the provider: job text, parsed CV and the criteria to probe."""
    profile = cached_profile(parsed_data)
    result = _ai_result(ai_result)
    focus, strong = [], []
    for row in result.criteria if result else []:
        weak = row.score < WEAK_SCORE or row.evidence_quote is None or row.meets_mandatory is False
        if not weak:
            strong.append(row.name)
            continue
        focus.append(
            dict(
                name=row.name,
                description=row.description,
                score=float(row.score),
                explanation=row.explanation,
                evidence_found=row.evidence_quote is not None,
                mandatory_not_met=row.meets_mandatory is False,
            )
        )
    context = dict(
        job=dict(
            title=job.get("title"),
            description=job.get("description"),
            requirements=job.get("requirements"),
        ),
        cv_profile_available=profile is not None,
        cv_profile=profile.profile.model_dump(mode="json") if profile else None,
        focus_criteria=focus[:FOCUS_MAX],
        strong_criteria=strong,
    )
    return _scrub_tree(context, pii)


def _clip(value: str, limit: int) -> str:
    return value[:limit].strip()


def normalize_questions(raw: object) -> PrepQuestions:
    try:
        parsed = LlmPrepQuestions.model_validate(raw)
        groups = {
            group: [
                PrepQuestion(
                    question=_clip(item.question, QUESTION_MAX),
                    look_for=_clip(item.look_for, LOOK_FOR_MAX),
                    related_criterion=_clip(item.related_criterion or "", CRITERION_MAX) or None,
                )
                for item in getattr(parsed, group)[:GROUP_MAX]
            ]
            for group in GROUPS
        }
        return PrepQuestions(**groups)
    except ValidationError:
        raise PrepInvalid from None


def _forbidden() -> AppError:
    return AppError(
        "Chỉ người phỏng vấn được giao mới thực hiện được thao tác này", 403, "forbidden"
    )


def _conflict() -> AppError:
    return AppError(
        "Ghi chú vừa được cập nhật ở nơi khác. Hãy tải lại rồi lưu lại.", 409, "version_conflict"
    )


def _invalid_output() -> AppError:
    return AppError(
        "AI trả về bộ câu hỏi không hợp lệ. Vui lòng thử tạo lại.", 502, "ai_invalid_output"
    )


class InterviewPrepService:
    """Question set and notes for one interview: HR reads, the assigned interviewer edits."""

    def __init__(self, session, settings: Settings, llm=None) -> None:
        self.session = session
        self.settings = settings
        self.llm = llm

    async def _row(self, principal, interview_id):
        # Cùng quy tắc xem như chi tiết buổi: HR hoặc người phỏng vấn được giao.
        from app.modules.interviews.service import InterviewService

        return await InterviewService(self.session)._visible_row(principal, interview_id)

    async def _out(self, interview_id: int, can_edit: bool) -> dict:
        prep = await self.session.get(InterviewPrep, interview_id, populate_existing=True)
        return dict(
            interview_id=interview_id,
            questions=prep.questions if prep else None,
            notes=prep.notes if prep else None,
            model=prep.model if prep else None,
            generated_at=prep.generated_at if prep else None,
            version=prep.version if prep else 0,
            can_edit=can_edit,
        )

    async def get(self, principal, interview_id: int) -> dict:
        interview, *_ = await self._row(principal, interview_id)
        out = await self._out(interview_id, interview.interviewer_id == principal.account_id)
        await self.session.rollback()
        return out

    async def generate(self, principal, interview_id: int) -> dict:
        interview, application, candidate, job, _interviewer, result = await self._row(
            principal, interview_id
        )
        if interview.interviewer_id != principal.account_id:
            raise _forbidden()
        if result is not None or interview.status in CLOSED_STATUSES:
            raise AppError(
                "Buổi phỏng vấn đã kết thúc hoặc đã hủy, không tạo được câu hỏi mới",
                409,
                "interview_closed",
            )
        if self.llm is None:
            raise AppError(
                "Chức năng AI chưa được cấu hình. Vui lòng liên hệ quản trị viên.",
                503,
                "ai_not_configured",
            )
        key = limiter_identifier(
            self.settings.require_limiter_secret(),
            "interview-prep-account",
            str(principal.account_id),
        )
        decision = await consume(self.session, key, PREP_LIMIT, clock.utcnow())
        await self.session.commit()
        if decision.blocked:
            raise AppError(
                "Bạn đã tạo câu hỏi quá nhiều lần. Vui lòng thử lại sau ít phút.",
                status_code=429,
                code="rate_limited",
                headers={"Retry-After": str(decision.retry_after or 60)},
            )

        cv = await self.session.get(CvSubmission, application.submission_id)
        context = build_prep_context(
            job=dict(title=job.title, description=job.description, requirements=job.requirements),
            parsed_data=cv.parsed_data if cv else None,
            ai_result=application.ai_result,
            pii=[candidate.full_name, str(candidate.email), candidate.phone or ""],
        )
        # Không giữ giao dịch mở trong lúc chờ nhà cung cấp AI.
        await self.session.rollback()
        timeout = min(self.settings.llm_timeout_seconds, INTERACTIVE_TIMEOUT_SECONDS)
        try:
            questions = normalize_questions(
                await self.llm.interview_questions(context, timeout=timeout)
            )
        except ScreeningProviderError as exc:
            logger.warning("Interview prep provider failure (%s)", exc.reason.value)
            if exc.reason is ReasonCode.INVALID_AI_OUTPUT:
                raise _invalid_output() from None
            raise AppError(
                "Dịch vụ AI tạm thời không phản hồi. Vui lòng thử lại sau.",
                503,
                "ai_unavailable",
            ) from None
        except PrepInvalid:
            logger.warning("Interview prep output could not be normalized")
            raise _invalid_output() from None

        now = clock.utcnow()
        values = dict(
            questions=questions.model_dump(mode="json"),
            model=(getattr(self.llm, "model", "") or "")[:100],
            generated_at=now,
            generated_by=principal.account_id,
            updated_at=now,
        )
        # Tạo lại chỉ thay bộ câu hỏi; ghi chú của người phỏng vấn được giữ nguyên.
        statement = insert(InterviewPrep).values(interview_id=interview_id, version=1, **values)
        statement = statement.on_conflict_do_update(
            index_elements=[InterviewPrep.interview_id],
            set_={**values, "version": InterviewPrep.version + 1},
        )
        await self.session.execute(statement)
        await self.session.commit()
        return await self._out(interview_id, True)

    async def save_notes(self, principal, interview_id: int, payload) -> dict:
        interview, *_ = await self._row(principal, interview_id)
        if interview.interviewer_id != principal.account_id:
            raise _forbidden()
        prep = await self.session.scalar(
            select(InterviewPrep)
            .where(InterviewPrep.interview_id == interview_id)
            .with_for_update()
        )
        now = clock.utcnow()
        notes = payload.notes or None
        if prep is None:
            if payload.version != 0:
                await self.session.rollback()
                raise _conflict()
            self.session.add(
                InterviewPrep(interview_id=interview_id, notes=notes, updated_at=now, version=1)
            )
        else:
            if payload.version != prep.version:
                await self.session.rollback()
                raise _conflict()
            prep.notes = notes
            prep.updated_at = now
            prep.version += 1
        try:
            await self.session.commit()
        except IntegrityError:
            # Hai lần lưu đầu tiên song song: khóa chính giữ đúng một bản ghi.
            await self.session.rollback()
            raise _conflict() from None
        return await self._out(interview_id, True)
