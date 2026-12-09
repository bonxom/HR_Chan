"""Candidate comparison agent: HR compares 2–5 pending applications of one posting.

The provider sees candidates only as labels A–E. Every candidate's name, email and phone
is scrubbed from the whole group's text. Mandatory results shown to HR come from the
saved AI scores; the model only writes the comparison text and a suggested order. HR
still invites or rejects in the review modal; nothing here changes an application.
"""

import logging
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy import select

from app.core import clock
from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.pii import scrub_tree
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import CallContext
from app.modules.applications.compare_schemas import (
    ASSESSMENT_MAX,
    LABELS,
    POINT_MAX,
    POINTS_MAX,
    REASON_MAX,
    SUMMARY_MAX,
    CompareIn,
    LlmComparison,
)
from app.modules.applications.models import Application, ApplicationStatus
from app.modules.applications.review_service import _saved_ai_result, audit_access
from app.modules.applications.screening_contracts import AiResult, ReasonCode
from app.modules.applications.screening_repository import cached_profile
from app.modules.audit.schemas import AuditAction
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.candidates.models import Candidate, CvSubmission
from app.modules.recruitment.models import JobPosting


class CompareInvalid(Exception):
    """Provider output that is inconsistent with the candidates that were sent."""


def _number(value) -> float | None:
    return None if value is None else float(value)


def _result(data) -> AiResult | None:
    if isinstance(data, AiResult):
        return data
    if not isinstance(data, dict):
        return None
    try:
        return AiResult.model_validate(data)
    except ValidationError:
        return None


def build_compare_context(*, job: dict, items: list[dict], pii: list[str]) -> dict:
    """Anonymized data envelope: job, criteria and one labelled entry per candidate."""
    first = next((r for r in (_result(item["ai_result"]) for item in items) if r), None)
    criteria = [
        dict(
            name=row.name,
            weight=float(row.weight),
            is_mandatory=row.is_mandatory,
            min_score=_number(row.min_score),
        )
        for row in (first.criteria if first else [])
    ]
    candidates = []
    for item in items:
        result = _result(item["ai_result"])
        profile = cached_profile(item.get("parsed_data"))
        candidates.append(
            dict(
                label=item["label"],
                ai_total_score=_number(item.get("ai_total_score")),
                recommendation=item.get("recommendation"),
                criteria=[
                    dict(
                        name=row.name,
                        score=float(row.score),
                        explanation=row.explanation,
                        evidence_found=row.evidence_quote is not None,
                        meets_mandatory=row.meets_mandatory,
                    )
                    for row in (result.criteria if result else [])
                ],
                cv_profile_available=profile is not None,
                cv_profile=profile.profile.model_dump(mode="json") if profile else None,
            )
        )
    context = dict(
        job=dict(title=job.get("title"), requirements=job.get("requirements"), criteria=criteria),
        candidates=candidates,
    )
    return scrub_tree(context, pii)


@dataclass(frozen=True)
class ComparedItem:
    strengths: list[str]
    weaknesses: list[str]
    mandatory_assessment: str
    rank: int
    rank_reason: str


@dataclass(frozen=True)
class Comparison:
    summary: str
    items: dict[str, ComparedItem]


def _points(values: list[str]) -> list[str]:
    points = [value.strip()[:POINT_MAX].strip() for value in values if value.strip()]
    if not points:
        raise CompareInvalid
    return points[:POINTS_MAX]


def normalize_comparison(raw: object, labels: list[str]) -> Comparison:
    try:
        parsed = LlmComparison.model_validate(raw)
    except ValidationError:
        raise CompareInvalid from None
    candidate_labels = [row.label for row in parsed.candidates]
    rank_labels = [row.label for row in parsed.ranking]
    # Mỗi nhãn đã gửi xuất hiện đúng một lần, thứ hạng liên tục 1..n.
    if sorted(candidate_labels) != sorted(labels) or sorted(rank_labels) != sorted(labels):
        raise CompareInvalid
    if sorted(row.rank for row in parsed.ranking) != list(range(1, len(labels) + 1)):
        raise CompareInvalid
    ranks = {row.label: row for row in parsed.ranking}
    items = {
        row.label: ComparedItem(
            strengths=_points(row.strengths),
            weaknesses=_points(row.weaknesses),
            mandatory_assessment=row.mandatory_assessment[:ASSESSMENT_MAX].strip(),
            rank=ranks[row.label].rank,
            rank_reason=ranks[row.label].reason[:REASON_MAX].strip(),
        )
        for row in parsed.candidates
    }
    return Comparison(summary=parsed.summary[:SUMMARY_MAX].strip(), items=items)


logger = logging.getLogger(__name__)

COMPARE_LIMIT = LimitRule(max_attempts=10, window_seconds=3600)
INTERACTIVE_TIMEOUT_SECONDS = 60.0


def _invalid_output() -> AppError:
    return AppError(
        "AI trả về kết quả so sánh không hợp lệ. Vui lòng thử lại.", 502, "ai_invalid_output"
    )


class ApplicationCompareService:
    def __init__(self, session, settings: Settings, llm=None) -> None:
        self.session = session
        self.settings = settings
        self.llm = llm

    async def _rows(self, ids: list[int]):
        rows = (
            await self.session.execute(
                select(Application, Candidate, CvSubmission, JobPosting)
                .join(Candidate, Candidate.id == Application.candidate_id)
                .join(CvSubmission, CvSubmission.id == Application.submission_id)
                .join(JobPosting, JobPosting.id == Application.job_id)
                .where(Application.id.in_(ids))
            )
        ).all()
        by_id = {row[0].id: row for row in rows}
        if len(by_id) != len(ids):
            raise AppError("Không tìm thấy hồ sơ", 404, "application_not_found")
        return [by_id[application_id] for application_id in ids]

    async def compare(self, actor_id, payload: CompareIn) -> dict:
        ids = payload.application_ids
        rows = await self._rows(ids)
        if len({application.job_id for application, *_ in rows}) != 1:
            raise AppError(
                "Chỉ so sánh được các hồ sơ của cùng một tin tuyển dụng", 422, "mixed_jobs"
            )
        if any(a.status != ApplicationStatus.PENDING_HR_REVIEW for a, *_ in rows):
            raise AppError("Chỉ so sánh được hồ sơ đang chờ HR duyệt", 409, "not_pending_review")
        results = [_saved_ai_result(application) for application, *_ in rows]
        if any(result is None for result in results):
            raise AppError("Có hồ sơ chưa có kết quả chấm điểm AI", 409, "not_scored")
        if self.llm is None:
            raise AppError(
                "Chức năng AI chưa được cấu hình. Vui lòng liên hệ quản trị viên.",
                503,
                "ai_not_configured",
            )
        key = limiter_identifier(
            self.settings.require_limiter_secret(), "candidate-compare-account", str(actor_id)
        )
        decision = await consume(self.session, key, COMPARE_LIMIT, clock.utcnow())
        await self.session.commit()
        if decision.blocked:
            raise AppError(
                "Bạn đã so sánh quá nhiều lần. Vui lòng thử lại sau ít phút.",
                status_code=429,
                code="rate_limited",
                headers={"Retry-After": str(decision.retry_after or 60)},
            )

        labels = list(LABELS[: len(rows)])
        job = rows[0][3]
        pii: list[str] = []
        for _, candidate, *_ in rows:
            pii += [candidate.full_name, str(candidate.email), candidate.phone or ""]
        items = []
        people = []
        for label, (application, candidate, cv, _), result in zip(
            labels, rows, results, strict=True
        ):
            items.append(
                dict(
                    label=label,
                    ai_total_score=application.ai_total_score,
                    recommendation=result.recommendation.value,
                    ai_result=result,
                    parsed_data=cv.parsed_data,
                )
            )
            people.append(
                dict(
                    application_id=application.id,
                    full_name=candidate.full_name,
                    ai_total_score=application.ai_total_score,
                    recommendation=result.recommendation.value,
                    mandatory=[
                        dict(
                            name=row.name,
                            score=row.score,
                            min_score=row.min_score,
                            met=row.meets_mandatory,
                        )
                        for row in result.criteria
                        if row.is_mandatory
                    ],
                )
            )
        context = build_compare_context(
            job=dict(title=job.title, requirements=job.requirements), items=items, pii=pii
        )
        job_id, job_title = job.id, job.title
        for application_id in ids:
            await audit_access(
                self.session, actor_id, AuditAction.APPLICATION_VIEWED, application_id
            )
        # Lưu nhật ký rồi đóng giao dịch trước khi chờ nhà cung cấp AI.
        await self.session.commit()

        timeout = min(self.settings.llm_timeout_seconds, INTERACTIVE_TIMEOUT_SECONDS)
        try:
            with ai_call_context(CallContext("API", actor_id)):
                comparison = normalize_comparison(
                    await self.llm.compare_candidates(context, timeout=timeout), labels
                )
        except ScreeningProviderError as exc:
            logger.warning("Candidate comparison provider failure (%s)", exc.reason.value)
            if exc.reason is ReasonCode.INVALID_AI_OUTPUT:
                raise _invalid_output() from None
            raise AppError(
                "Dịch vụ AI tạm thời không phản hồi. Vui lòng thử lại sau.",
                503,
                "ai_unavailable",
            ) from None
        except CompareInvalid:
            logger.warning("Candidate comparison output was inconsistent")
            raise _invalid_output() from None

        candidates = []
        for label, person in zip(labels, people, strict=True):
            item = comparison.items[label]
            candidates.append(
                dict(
                    **person,
                    label=label,
                    rank=item.rank,
                    rank_reason=item.rank_reason,
                    strengths=item.strengths,
                    weaknesses=item.weaknesses,
                    mandatory_assessment=item.mandatory_assessment,
                )
            )
        candidates.sort(key=lambda row: row["rank"])
        return dict(
            job_id=job_id,
            job_title=job_title,
            model=(getattr(self.llm, "model", "") or "")[:100],
            generated_at=clock.utcnow(),
            summary=comparison.summary,
            candidates=candidates,
        )
