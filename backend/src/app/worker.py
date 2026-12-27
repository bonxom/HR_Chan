"""Background jobs: posting expiry/retention, email outbox delivery and probation sweeps.

Runs as its own process, never inside the API: ``uv run python -m app.worker``.
It sweeps once at startup, then every ``JOB_EXPIRY_INTERVAL_SECONDS`` via APScheduler.
Retention also runs at startup and daily at 02:00 in UTC+7, on its own schedule.
Queued outbox mail is delivered every ``EMAIL_OUTBOX_INTERVAL_SECONDS`` (30 s), and
abandoned immediate mail (API stopped mid-send) is marked FAILED on the same cadence.
It does not run migrations. Logs never include the database URL or exception text,
which may carry credentials; failures are reported by exception type only.
"""

import asyncio
import logging
import signal
import time
from datetime import UTC, datetime
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core import clock
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.otp.cleanup import purge_stale_codes
from app.integrations.email.service import IEmailService, build_email_service
from app.integrations.factories import (
    build_cv_storage,
    build_embedding_client,
    build_google_workspace,
    build_screening_llm,
)
from app.modules.ai_usage.metering import MeteringService
from app.modules.applications.reminders import remind_overdue_reviews
from app.modules.applications.worker import screen_due_batch
from app.modules.candidates.cleanup import cleanup_expired_submissions
from app.modules.interviews.reminders import remind_overdue_interviews
from app.modules.interviews.service import advance_started_interviews
from app.modules.job_matching.indexing import index_open_jobs
from app.modules.notifications.seeds import ensure_email_templates
from app.modules.notifications.worker import deliver_due_batch, fail_abandoned_immediate
from app.modules.probation.account_service import lock_failed_after_end
from app.modules.probation.calendar_sync import ProbationCalendarSync
from app.modules.probation.reminders import send_probation_reminders
from app.modules.recruitment.retention import COMPANY_TZ
from app.modules.recruitment.service import JobPostingService
from app.modules.responses.calendar_sync import CalendarCancellationSweep
from app.modules.responses.expiry import ResponseExpirySweep
from app.modules.talent_pool.indexing import index_talent_cvs

logger = logging.getLogger(__name__)

SWEEP_JOB_ID = "close-expired-jobs"
PURGE_JOB_ID = "purge-closed-jobs"
OUTBOX_JOB_ID = "deliver-email-outbox"
ABANDONED_JOB_ID = "fail-abandoned-immediate-email"
CV_CLEANUP_JOB_ID = "cleanup-expired-cv-submissions"
OTP_CLEANUP_JOB_ID = "purge-stale-otp-codes"
SCREENING_JOB_ID = "screen-cv-applications"
REVIEW_REMINDER_JOB_ID = "remind-overdue-reviews"
INTERVIEW_REMINDER_JOB_ID = "remind-overdue-interviews"
RESPONSE_EXPIRY_JOB_ID = "expire-response-links"
CALENDAR_SYNC_JOB_ID = "retry-calendar-cancellations"
INTERVIEW_ADVANCE_JOB_ID = "advance-started-interviews"
PROBATION_LOCK_JOB_ID = "lock-failed-trainees"
PROBATION_REMINDER_JOB_ID = "remind-probations"
PROBATION_CALENDAR_JOB_ID = "sync-probation-calendar"
JOB_EMBEDDING_JOB_ID = "embed-open-jobs"
HEARTBEAT_JOB_ID = "worker-heartbeat"
HEARTBEAT_INTERVAL_SECONDS = 30


def touch_heartbeat(path: str | Path, now_epoch: float | None = None) -> None:
    """Write the current ISO timestamp and epoch so the container healthcheck can read it."""
    moment = time.time() if now_epoch is None else now_epoch
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        f"{datetime.fromtimestamp(moment, UTC).isoformat()}\n{moment:.6f}\n",
        encoding="utf-8",
    )


def heartbeat_is_fresh(path: str | Path, max_age_seconds: float = 90) -> bool:
    """True when the heartbeat file exists and its epoch is no older than the limit."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
        epoch = float(lines[-1])
    except (OSError, ValueError, IndexError):
        return False
    age = time.time() - epoch
    return 0 <= age <= max_age_seconds


async def close_expired_once(session_factory: async_sessionmaker[AsyncSession]) -> int:
    """Run one expiry sweep in its own session and return how many postings were closed."""
    async with session_factory() as session:
        closed = await JobPostingService(session).close_expired_jobs()
    return len(closed)


async def purge_closed_once(session_factory: async_sessionmaker[AsyncSession]) -> int:
    """One retention sweep in an independent database session."""
    async with session_factory() as session:
        purged = await JobPostingService(session).purge_closed_jobs()
    return len(purged)


# Task được theo dõi riêng để Ctrl+C/shutdown không hủy giữa lúc đang commit.
# asyncio.shield bảo vệ tác vụ con; drain chờ xong rồi mới đóng kết nối database.
class _Sweeper:
    """Runs sweeps as tracked tasks so shutdown can let an in-flight one commit.

    APScheduler's asyncio executor cancels running job futures on shutdown; each sweep
    therefore runs in its own task, shielded from that cancellation and drained before
    the engine is disposed.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._active: set[asyncio.Task[None]] = set()
        self._closing = False

    async def run(self) -> None:
        if self._closing:
            return
        task = asyncio.ensure_future(self._sweep())
        self._active.add(task)
        task.add_done_callback(self._active.discard)
        await asyncio.shield(task)

    async def _sweep(self) -> None:
        try:
            closed = await close_expired_once(self._session_factory)
        except Exception as exc:  # one failed sweep must not stop later ones
            logger.error("Expired job sweep failed (%s)", type(exc).__name__)
            return
        if closed:
            logger.info("Closed %d expired job posting(s)", closed)

    async def drain(self) -> None:
        """Refuse new sweeps and wait for running ones to finish their transaction."""
        self._closing = True
        if self._active:
            await asyncio.gather(*self._active, return_exceptions=True)


class _AiUsageRecoverySweeper(_Sweeper):
    def __init__(self, session_factory, meter):
        super().__init__(session_factory)
        self._meter = meter

    async def _sweep(self):
        try:
            await self._meter.recover_expired(clock.utcnow())
        except Exception as exc:
            logger.error("AI accounting recovery failed (%s)", type(exc).__name__)


class _ScreeningSweeper(_Sweeper):
    def __init__(self, session_factory, storage, llm, settings, stop_event):
        super().__init__(session_factory)
        self._storage = storage
        self._llm = llm
        self._settings = settings
        self._stop_event = stop_event

    async def _sweep(self) -> None:
        try:
            completed = await screen_due_batch(
                self._session_factory,
                self._storage,
                self._llm,
                self._settings,
                stopping=lambda: self._closing or self._stop_event.is_set(),
            )
        except Exception as exc:
            logger.error("Application screening sweep failed (%s)", type(exc).__name__)
            return
        if completed:
            logger.info("Screened %d application(s)", completed)


class _Purger(_Sweeper):
    # Dùng lại cơ chế shutdown an toàn nhưng chạy retention trong session riêng,
    # độc lập với tác vụ đóng tin hết hạn.
    async def _sweep(self) -> None:
        try:
            purged = await purge_closed_once(self._session_factory)
        except Exception as exc:
            logger.error("Closed job retention sweep failed (%s)", type(exc).__name__)
            return
        if purged:
            logger.info("Purged %d closed job posting(s)", purged)


class _OutboxDeliverer(_Sweeper):
    # Mỗi lượt gửi tối đa N thư xếp hàng; shutdown chờ lượt đang chạy ghi xong kết quả.
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        email_service: IEmailService,
        settings: Settings,
    ) -> None:
        super().__init__(session_factory)
        self._email_service = email_service
        self._settings = settings

    async def _sweep(self) -> None:
        try:
            sent = await deliver_due_batch(
                self._session_factory, self._email_service, self._settings, clock.utcnow()
            )
        except Exception as exc:
            logger.error("Email outbox batch failed (%s)", type(exc).__name__)
            return
        if sent:
            logger.info("Processed %d outbox email(s)", sent)


class _CvCleaner(_Sweeper):
    # Dọn CV tạm quá 24 giờ chưa thành hồ sơ; chỉ trong kho CV riêng của tính năng.
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], storage) -> None:
        super().__init__(session_factory)
        self._storage = storage

    async def _sweep(self) -> None:
        if self._storage is None:
            logger.warning("CV cleanup skipped: CV storage is not configured")
            return
        try:
            removed = await cleanup_expired_submissions(
                self._session_factory, self._storage, clock.utcnow()
            )
        except Exception as exc:
            logger.error("CV cleanup failed (%s)", type(exc).__name__)
            return
        if removed:
            logger.info("Removed %d expired CV submission(s)", removed)


class _ReviewReminder(_Sweeper):
    def __init__(self, session_factory, settings):
        super().__init__(session_factory)
        self._settings = settings

    async def _sweep(self):
        try:
            await remind_overdue_reviews(self._session_factory, self._settings)
        except Exception as exc:
            logger.error("Review reminders failed (%s)", type(exc).__name__)


class _InterviewReminder(_ReviewReminder):
    async def _sweep(self):
        try:
            await remind_overdue_interviews(self._session_factory, self._settings)
        except Exception as exc:
            logger.error("Interview reminders failed (%s)", type(exc).__name__)


class _ResponseExpiry(_Sweeper):
    def __init__(self, session_factory, settings):
        super().__init__(session_factory)
        self._sweep_service = ResponseExpirySweep(session_factory, settings)

    async def _sweep(self):
        try:
            await self._sweep_service.run()
        except Exception as exc:
            logger.error("Response expiry sweep failed (%s)", type(exc).__name__)


class _InterviewAdvance(_Sweeper):
    """Buổi đã xác nhận qua giờ bắt đầu → hồ sơ Chờ kết quả phỏng vấn."""

    async def _sweep(self):
        try:
            await advance_started_interviews(self._session_factory)
        except Exception as exc:
            logger.error("Interview advance sweep failed (%s)", type(exc).__name__)


class _JobEmbedder(_Sweeper):
    """Tạo embedding cho tin OPEN (UC2.03) và CV trong Talent Pool còn consent chưa có
    vector; lỗi AI thì để lần sau."""

    def __init__(self, session_factory, embedder):
        super().__init__(session_factory)
        self._embedder = embedder

    async def _sweep(self):
        for label, step in (("open job", index_open_jobs), ("talent CV", index_talent_cvs)):
            try:
                indexed = await step(self._session_factory, self._embedder)
            except Exception as exc:
                logger.error("Embedding sweep for %s failed (%s)", label, type(exc).__name__)
                continue
            if indexed:
                logger.info("Embedded %d %s(s)", indexed, label)


class _CalendarSync(_Sweeper):
    def __init__(self, session_factory, google):
        super().__init__(session_factory)
        self._sweep_service = CalendarCancellationSweep(session_factory, google)

    async def _sweep(self):
        try:
            await self._sweep_service.run()
        except Exception as exc:
            logger.error("Calendar sync sweep failed (%s)", type(exc).__name__)


class _ProbationCalendar(_Sweeper):
    """Đồng bộ task thử việc lên Google Calendar của nhân viên (sự kiện cả ngày)."""

    def __init__(self, session_factory, google, settings):
        super().__init__(session_factory)
        self._sync = ProbationCalendarSync(
            session_factory, google, app_url=settings.public_base_url
        )

    async def _sweep(self):
        try:
            changed = await self._sync.run()
        except Exception as exc:
            logger.error("Probation calendar sync failed (%s)", type(exc).__name__)
            return
        if changed:
            logger.info("Synced %d probation calendar event(s)", changed)


class _ProbationLocker(_Sweeper):
    """BR44: khóa tài khoản thử việc Không đạt sau ngày kết thúc."""

    async def _sweep(self):
        try:
            await lock_failed_after_end(self._session_factory)
        except Exception as exc:
            logger.error("Probation auto-lock failed (%s)", type(exc).__name__)


class _ProbationReminder(_ReviewReminder):
    """BR60, BR62: nhắc kết luận (quản lý, HR) và nhắc hạn nộp task (nhân viên)."""

    async def _sweep(self):
        try:
            await send_probation_reminders(self._session_factory, self._settings)
        except Exception as exc:
            logger.error("Probation reminders failed (%s)", type(exc).__name__)


class _OtpPurger(_Sweeper):
    # Xóa OTP đã hết hạn quá 24 giờ để không giữ FK tới tin/CV mãi.
    async def _sweep(self) -> None:
        try:
            removed = await purge_stale_codes(self._session_factory, clock.utcnow())
        except Exception as exc:
            logger.error("OTP cleanup failed (%s)", type(exc).__name__)
            return
        if removed:
            logger.info("Removed %d stale OTP code(s)", removed)


class _AbandonedImmediateCloser(_Sweeper):
    # Chốt FAILED thư gửi ngay bị bỏ dở khi API dừng giữa chừng; không gửi lại.
    async def _sweep(self) -> None:
        try:
            closed = await fail_abandoned_immediate(self._session_factory, clock.utcnow())
        except Exception as exc:
            logger.error("Abandoned immediate email sweep failed (%s)", type(exc).__name__)
            return
        if closed:
            logger.info("Closed %d abandoned immediate email(s)", closed)


async def run_worker(settings: Settings, stop_event: asyncio.Event) -> None:
    """Sweep now, then on the configured interval until ``stop_event`` is set."""
    # Dựng dịch vụ email trước engine: cấu hình sai thì dừng mà không rò kết nối.
    email_service = build_email_service(settings)
    engine = create_async_engine(str(settings.database_url), pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    sweeper = _Sweeper(session_factory)
    purger = _Purger(session_factory)
    outbox = _OutboxDeliverer(session_factory, email_service, settings)
    abandoned = _AbandonedImmediateCloser(session_factory)
    storage = build_cv_storage(settings)
    cv_cleaner = _CvCleaner(session_factory, storage)
    otp_purger = _OtpPurger(session_factory)
    review_reminder = _ReviewReminder(session_factory, settings)
    interview_reminder = _InterviewReminder(session_factory, settings)
    response_expiry = _ResponseExpiry(session_factory, settings)
    google = build_google_workspace(settings)
    calendar_sync = _CalendarSync(session_factory, google)
    probation_calendar = _ProbationCalendar(session_factory, google, settings)
    interview_advance = _InterviewAdvance(session_factory)
    probation_locker = _ProbationLocker(session_factory)
    probation_reminder = _ProbationReminder(session_factory, settings)
    scheduler = AsyncIOScheduler()
    started = False
    llm = None
    embedder = None
    job_embedder = None
    screening = None
    ai_usage_meter = MeteringService(session_factory)
    ai_usage_recovery = _AiUsageRecoverySweeper(session_factory, ai_usage_meter)
    try:
        llm = build_screening_llm(settings, meter=ai_usage_meter)
        embedder = build_embedding_client(settings, meter=ai_usage_meter)
        screening = _ScreeningSweeper(session_factory, storage, llm, settings, stop_event)
        try:
            touch_heartbeat(settings.worker_heartbeat_path)
        except OSError as exc:
            logger.warning("Worker heartbeat not written (%s)", type(exc).__name__)
        await ensure_email_templates(session_factory)
        await sweeper.run()
        scheduler.add_job(
            sweeper.run,
            "interval",
            seconds=settings.job_expiry_interval_seconds,
            id=SWEEP_JOB_ID,
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            purger.run,
            # Cron theo UTC+7; khác với khoảng quét đóng tin tính bằng giây ở trên.
            "cron",
            hour=2,
            minute=0,
            timezone=COMPANY_TZ,
            id=PURGE_JOB_ID,
            max_instances=1,
            coalesce=True,
        )
        # Outbox chạy theo chu kỳ riêng; nhiều tiến trình worker vẫn an toàn nhờ
        # FOR UPDATE SKIP LOCKED trong database.
        scheduler.add_job(
            outbox.run,
            "interval",
            seconds=settings.email_outbox_interval_seconds,
            id=OUTBOX_JOB_ID,
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            abandoned.run,
            "interval",
            seconds=settings.email_outbox_interval_seconds,
            id=ABANDONED_JOB_ID,
            max_instances=1,
            coalesce=True,
        )
        for runner, job_id in ((cv_cleaner, CV_CLEANUP_JOB_ID), (otp_purger, OTP_CLEANUP_JOB_ID)):
            scheduler.add_job(
                runner.run,
                "interval",
                seconds=settings.application_cleanup_interval_seconds,
                id=job_id,
                max_instances=1,
                coalesce=True,
            )
        scheduler.add_job(
            screening.run,
            "interval",
            seconds=settings.screening_interval_seconds,
            id=SCREENING_JOB_ID,
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            ai_usage_recovery.run,
            "interval",
            seconds=60,
            id="ai_usage_recovery",
            max_instances=1,
            coalesce=True,
        )
        scheduler.start()
        started = True
        logger.info(
            "Job expiry worker started (interval %d seconds)",
            settings.job_expiry_interval_seconds,
        )
        scheduler.add_job(
            touch_heartbeat,
            "interval",
            seconds=HEARTBEAT_INTERVAL_SECONDS,
            args=[settings.worker_heartbeat_path],
            id=HEARTBEAT_JOB_ID,
            max_instances=1,
            coalesce=True,
        )
        # Quét bù tin đủ hạn khi worker từng bị tắt. Scheduler đã chạy nên việc
        # dọn nhiều tin cũ không chặn lịch đóng tin hết hạn.
        await purger.run()
        await ai_usage_recovery.run()
        await screening.run()
        scheduler.add_job(
            review_reminder.run,
            "interval",
            seconds=30,
            id=REVIEW_REMINDER_JOB_ID,
            max_instances=1,
            coalesce=True,
        )
        await review_reminder.run()
        scheduler.add_job(
            interview_reminder.run,
            "interval",
            seconds=30,
            id=INTERVIEW_REMINDER_JOB_ID,
            max_instances=1,
            coalesce=True,
        )
        await interview_reminder.run()
        for runner, job_id in (
            (response_expiry, RESPONSE_EXPIRY_JOB_ID),
            (calendar_sync, CALENDAR_SYNC_JOB_ID),
            (interview_advance, INTERVIEW_ADVANCE_JOB_ID),
            (probation_locker, PROBATION_LOCK_JOB_ID),
            (probation_reminder, PROBATION_REMINDER_JOB_ID),
            (probation_calendar, PROBATION_CALENDAR_JOB_ID),
        ):
            scheduler.add_job(
                runner.run,
                "interval",
                seconds=60,
                id=job_id,
                max_instances=1,
                coalesce=True,
            )
            await runner.run()
        if embedder is not None:
            job_embedder = _JobEmbedder(session_factory, embedder)
            scheduler.add_job(
                job_embedder.run,
                "interval",
                seconds=settings.job_embedding_interval_seconds,
                id=JOB_EMBEDDING_JOB_ID,
                max_instances=1,
                coalesce=True,
            )
        await stop_event.wait()
    finally:
        if started:
            scheduler.pause()
        await sweeper.drain()
        await purger.drain()
        await outbox.drain()
        await abandoned.drain()
        await cv_cleaner.drain()
        await otp_purger.drain()
        if screening is not None:
            await screening.drain()
        await review_reminder.drain()
        await interview_reminder.drain()
        await response_expiry.drain()
        await calendar_sync.drain()
        await interview_advance.drain()
        await probation_locker.drain()
        await probation_reminder.drain()
        if job_embedder is not None:
            await job_embedder.drain()
        await ai_usage_recovery.drain()
        if started:
            scheduler.shutdown(wait=False)
            # AsyncIOScheduler.shutdown is dispatched onto the loop; let it run.
            await asyncio.sleep(0)
        try:
            if llm is not None:
                await llm.aclose()
            if embedder is not None:
                await embedder.aclose()
        finally:
            try:
                Path(settings.worker_heartbeat_path).unlink(missing_ok=True)
            except OSError:
                pass
            await engine.dispose()
        logger.info("Job expiry worker stopped")


async def _serve(settings: Settings) -> None:
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, stop_event.set)
        except (NotImplementedError, RuntimeError):
            # Windows: Ctrl+C cancels the main task instead; run_worker's finally
            # still drains the running sweep and disposes the engine.
            pass
    await run_worker(settings, stop_event)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    try:
        asyncio.run(_serve(settings))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
