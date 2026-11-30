import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import DateTime, and_, func, or_, select, text

from app.modules.accounts.models import Account
from app.modules.applications.models import Application, ApplicationScore, ApplicationStatus
from app.modules.candidates.consent_models import TalentPoolConsent
from app.modules.candidates.models import Candidate
from app.modules.interviews.models import Interview, InterviewResult, InterviewStatus
from app.modules.interviews.schemas import InterviewView
from app.modules.recruitment.models import Criterion, JobPosting

COMPANY_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
# BR52: nhập kết quả trong 2 ngày làm việc sau giờ bắt đầu (không thuộc nhóm Admin cấu hình).
RESULT_DAYS = 2
logger = logging.getLogger(__name__)


def _company_start(day) -> datetime:
    return datetime.combine(day, time.min, tzinfo=COMPANY_TZ)


UPCOMING_STATUSES = (
    InterviewStatus.SCHEDULED,
    InterviewStatus.CONFIRMED,
    InterviewStatus.RESCHEDULE_REQUESTED,
)
GRADABLE_APPLICATION = (
    ApplicationStatus.INTERVIEW_CONFIRMED,
    ApplicationStatus.AWAITING_INTERVIEW_RESULT,
)


def _view_conditions(view, now):
    no_result = InterviewResult.interview_id.is_(None)
    if view == InterviewView.UPCOMING:
        return [no_result, Interview.status.in_(UPCOMING_STATUSES), Interview.end_at > now]
    if view == InterviewView.TO_GRADE:
        # Phải khớp _can_enter ở service.
        return [
            no_result,
            Interview.status == InterviewStatus.CONFIRMED,
            Interview.start_at <= now,
            Application.status.in_(GRADABLE_APPLICATION),
        ]
    if view == InterviewView.GRADED:
        return [InterviewResult.interview_id.is_not(None)]
    return []


async def list_interviews(session, filters, now, interviewer_id=None):
    query = (
        select(Interview, Application, Candidate, JobPosting, Account, InterviewResult)
        .join(Application, Application.id == Interview.application_id)
        .join(Candidate, Candidate.id == Application.candidate_id)
        .join(JobPosting, JobPosting.id == Application.job_id)
        .join(Account, Account.id == Interview.interviewer_id)
        .outerjoin(InterviewResult, InterviewResult.interview_id == Interview.id)
    )
    conditions = []
    if interviewer_id is not None:
        conditions.append(Interview.interviewer_id == interviewer_id)
    if filters.status is not None:
        conditions.append(Interview.status == filters.status)
    if filters.date_from is not None:
        conditions.append(Interview.start_at >= _company_start(filters.date_from))
    if filters.date_to is not None:
        conditions.append(Interview.start_at < _company_start(filters.date_to + timedelta(days=1)))
    if filters.view == InterviewView.OVERDUE:
        ids = [row[0].id for row in await overdue_candidates(session, now, interviewer_id)]
        conditions.append(Interview.id.in_(ids))
    else:
        conditions.extend(_view_conditions(filters.view, now))
    query = query.where(*conditions)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = (
        await session.execute(
            query.order_by(Interview.start_at, Interview.id)
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    ).all()
    return rows, total


async def interview_row(session, interview_id):
    return (
        await session.execute(
            select(Interview, Application, Candidate, JobPosting, Account, InterviewResult)
            .join(Application, Application.id == Interview.application_id)
            .join(Candidate, Candidate.id == Application.candidate_id)
            .join(JobPosting, JobPosting.id == Application.job_id)
            .join(Account, Account.id == Interview.interviewer_id)
            .outerjoin(InterviewResult, InterviewResult.interview_id == Interview.id)
            .where(Interview.id == interview_id)
        )
    ).one_or_none()


async def criteria_with_scores(session, application):
    """Mọi tiêu chí của phiên bản tiêu chí của hồ sơ, kèm điểm AI nếu có."""
    if application.criteria_set_id is None:
        return []
    return (
        await session.execute(
            select(Criterion, ApplicationScore)
            .outerjoin(
                ApplicationScore,
                and_(
                    ApplicationScore.criterion_id == Criterion.id,
                    ApplicationScore.application_id == application.id,
                ),
            )
            .where(Criterion.criteria_set_id == application.criteria_set_id)
            .order_by(Criterion.id)
        )
    ).all()


async def lock_for_decision(session, application_id, interview_id, *, skip_locked=False):
    """Khóa hồ sơ trước rồi buổi phỏng vấn (cùng thứ tự với luồng phản hồi/hết hạn)."""
    application = await session.scalar(
        select(Application)
        .where(Application.id == application_id)
        .with_for_update(skip_locked=skip_locked)
        .execution_options(populate_existing=True)
    )
    if application is None:
        return None, None
    interview = await session.scalar(
        select(Interview)
        .where(Interview.id == interview_id)
        .with_for_update(skip_locked=skip_locked)
        .execution_options(populate_existing=True)
    )
    return application, interview


async def due_interview_ids(session, now, limit, after_id=0):
    return list(
        await session.scalars(
            select(Interview.id)
            .join(Application, Application.id == Interview.application_id)
            .where(
                Interview.status == InterviewStatus.CONFIRMED,
                Interview.start_at <= now,
                Application.status == ApplicationStatus.INTERVIEW_CONFIRMED,
                Interview.id > after_id,
            )
            .order_by(Interview.id)
            .limit(limit)
        )
    )


async def has_active_consent(session, candidate_id, now):
    return bool(
        await session.scalar(
            select(func.count())
            .select_from(TalentPoolConsent)
            .where(
                TalentPoolConsent.candidate_id == candidate_id,
                TalentPoolConsent.revoked_at.is_(None),
                TalentPoolConsent.expires_at > now,
            )
        )
    )


async def expired_invites(session, interview_ids, now):
    """Buổi có link xác nhận còn mở nhưng đã quá hạn (sweep hết hạn chưa chạy tới)."""
    if not interview_ids:
        return set()
    from app.core.response_links import LinkPurpose, ResponseLink

    return set(
        await session.scalars(
            select(ResponseLink.interview_id).where(
                ResponseLink.interview_id.in_(interview_ids),
                ResponseLink.purpose == LinkPurpose.CONFIRM_INTERVIEW,
                ResponseLink.used_at.is_(None),
                ResponseLink.invalidated_at.is_(None),
                ResponseLink.expires_at <= now,
            )
        )
    )


# ---- quá hạn (BR50, BR52) ----------------------------------------------------------------

_REQUEST_DUES = text(
    """
    SELECT DISTINCT ON (rl.interview_id) rl.interview_id,
           ae.metadata -> 'changes' ->> 'handle_due_at'
    FROM audit_events ae
    JOIN response_links rl ON rl.id = CASE
        WHEN (ae.metadata -> 'changes' ->> 'response_link_id') ~ '^[0-9]+$'
        THEN (ae.metadata -> 'changes' ->> 'response_link_id')::bigint END
    WHERE ae.action = 'interview.reschedule_requested'
      AND ae.outcome = 'SUCCESS'
      AND ae.target_type = 'application'
      AND ae.target_id = ANY(:applications)
      AND rl.interview_id = ANY(:interviews)
      AND rl.application_id::text = ae.target_id
    ORDER BY rl.interview_id, ae.timestamp DESC, ae.id DESC
    """
)


def _parse_due(raw, interview_id):
    try:
        due = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        due = None
    if due is None or due.tzinfo is None:
        logger.warning("Reschedule due unknown for interview_id=%s", interview_id)
        return None
    return due


async def overdue_info(session, rows, now):
    """Hạn xử lý yêu cầu đổi lịch / hạn nhập kết quả cho các dòng (interview, application, result).

    Hạn đổi lịch lấy từ nhật ký của lần xin đổi mới nhất thuộc chính buổi này (ghi cùng giao
    dịch với yêu cầu). Hạn kết quả = working_deadline(start_at, 2). Quá hạn khi hạn < now.
    """
    requests = {
        interview.id: application.id
        for interview, application, result in rows
        if interview.status == InterviewStatus.RESCHEDULE_REQUESTED
        and application.status == ApplicationStatus.INTERVIEW_INVITED
    }
    gradable = [
        interview.id
        for interview, application, result in rows
        if result is None
        and interview.status == InterviewStatus.CONFIRMED
        and application.status in GRADABLE_APPLICATION
        and interview.start_at <= now
    ]
    info = {}
    if requests:
        found = await session.execute(
            _REQUEST_DUES,
            {
                "applications": [str(app_id) for app_id in requests.values()],
                "interviews": list(requests),
            },
        )
        for interview_id, raw in found.all():
            info[interview_id] = {"reschedule_due_at": _parse_due(raw, interview_id)}
        for interview_id in set(requests) - set(info):
            # Không có sự kiện xin đổi lịch khớp: hạn không xác định, không nhắc.
            logger.warning("Reschedule due unknown for interview_id=%s", interview_id)
            info[interview_id] = {"reschedule_due_at": None}
    if gradable:
        deadline = func.working_deadline(
            Interview.start_at, RESULT_DAYS, type_=DateTime(timezone=True)
        )
        for interview_id, due in await session.execute(
            select(Interview.id, deadline).where(Interview.id.in_(gradable))
        ):
            info[interview_id] = {"result_due_at": due}
    result = {}
    for interview_id, dues in info.items():
        due = dues.get("reschedule_due_at") or dues.get("result_due_at")
        result[interview_id] = {
            "reschedule_due_at": dues.get("reschedule_due_at"),
            "result_due_at": dues.get("result_due_at"),
            "overdue": due is not None and due < now,
        }
    return result


async def overdue_candidates(session, now, interviewer_id=None):
    """Mọi buổi đang quá hạn (kèm tin và thông tin hạn), dùng cho view overdue và email nhắc."""
    query = (
        select(Interview, Application, InterviewResult, JobPosting)
        .join(Application, Application.id == Interview.application_id)
        .join(JobPosting, JobPosting.id == Application.job_id)
        .outerjoin(InterviewResult, InterviewResult.interview_id == Interview.id)
        .where(
            or_(
                and_(
                    Interview.status == InterviewStatus.RESCHEDULE_REQUESTED,
                    Application.status == ApplicationStatus.INTERVIEW_INVITED,
                ),
                and_(
                    Interview.status == InterviewStatus.CONFIRMED,
                    Application.status.in_(GRADABLE_APPLICATION),
                    InterviewResult.interview_id.is_(None),
                    Interview.start_at <= now,
                ),
            )
        )
        .order_by(Interview.start_at, Interview.id)
    )
    if interviewer_id is not None:
        # Người phỏng vấn chỉ có việc quá hạn nhập kết quả của chính mình.
        query = query.where(
            Interview.interviewer_id == interviewer_id,
            Interview.status == InterviewStatus.CONFIRMED,
        )
    rows = (await session.execute(query)).all()
    info = await overdue_info(session, [(i, a, r) for i, a, r, _ in rows], now)
    return [
        (interview, application, job, info[interview.id])
        for interview, application, _, job in rows
        if info.get(interview.id, {}).get("overdue")
    ]
