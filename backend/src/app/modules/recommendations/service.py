"""UC2.03: recommend open jobs for a freshly uploaded CV.

The CV is read from the encrypted store and its text extracted in memory only; the
text is never stored or logged. Failure to read it returns ``unavailable`` so the
candidate falls back to the plain job list instead of being blocked.
"""

import asyncio
import logging

from app.core import clock
from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.applications.service import ApplicationService
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.candidates.documents import extract_cv_text
from app.modules.candidates.envelope import unpack
from app.modules.recommendations import repository
from app.modules.recommendations.matching import JobMatcher, JobProfile, KeywordJobMatcher
from app.modules.recruitment.service import company_today

logger = logging.getLogger(__name__)

DEFAULT_THRESHOLD = 40
MAX_RESULTS = 5  # BR18
RECOMMEND_LIMIT = LimitRule(max_attempts=30, window_seconds=3600)


def _rate_limited(retry_after: int | None) -> AppError:
    return AppError(
        "Bạn thao tác quá nhanh. Vui lòng thử lại sau ít phút.",
        status_code=429,
        code="rate_limited",
        headers={"Retry-After": str(retry_after or 60)},
    )


class RecommendationService:
    def __init__(self, session, settings: Settings, matcher: JobMatcher | None = None) -> None:
        self.session = session
        self.settings = settings
        self.matcher = matcher or KeywordJobMatcher()

    async def recommend(self, *, submission_id: int, token: str, storage, client_ip: str) -> dict:
        now = clock.utcnow()
        key = limiter_identifier(
            self.settings.require_limiter_secret(), "job-recommendations-ip", client_ip
        )
        decision = await consume(self.session, key, RECOMMEND_LIMIT, now)
        # Bộ đếm được commit ngay, kể cả khi yêu cầu bị từ chối ở bước sau.
        await self.session.commit()
        if decision.blocked:
            raise _rate_limited(decision.retry_after)

        submission = await ApplicationService(self.session, self.settings).verified_submission(
            submission_id, token
        )
        threshold = await self._threshold()
        try:
            cv, _contact = unpack(await storage.get(submission.cv_storage_key))
            extracted = await asyncio.to_thread(
                extract_cv_text, cv, submission.cv_original_name or ""
            )
            cv_text = extracted.text
        except Exception as exc:  # CvRejected, StorageError, EnvelopeFormatError, OSError...
            logger.warning("CV text unavailable for recommendations (%s)", type(exc).__name__)
            return dict(status="unavailable", threshold=threshold, items=[])

        rows = await repository.open_jobs(self.session, company_today(now))
        names = await repository.criteria_names(
            self.session,
            [job.current_criteria_set_id for job, _ in rows if job.current_criteria_set_id],
        )
        profiles = [
            JobProfile(
                id=job.id,
                title=job.title,
                criteria=tuple(names.get(job.current_criteria_set_id, ())),
                requirements=job.requirements,
                description=job.description,
            )
            for job, _ in rows
        ]
        scores = {match.job_id: match for match in self.matcher.match(cv_text, profiles)}
        ranked = sorted(
            (
                (job, department, scores[job.id])
                for job, department in rows
                if scores[job.id].score >= threshold
            ),
            # Điểm cao trước; cùng điểm thì hạn nộp gần hơn trước.
            key=lambda row: (-row[2].score, row[0].deadline, row[0].id),
        )[:MAX_RESULTS]
        items = [
            dict(
                job_id=job.id,
                title=job.title,
                department=department,
                location=job.location,
                deadline=job.deadline,
                score=match.score,
                reasons=list(match.reasons),
            )
            for job, department, match in ranked
        ]
        return dict(status="ok" if items else "no_match", threshold=threshold, items=items)

    async def _threshold(self) -> int:
        value = await repository.setting_value(self.session, "recommendation_threshold")
        return DEFAULT_THRESHOLD if value is None else int(value)
