"""Mirror probation tasks as all-day events on the trainee's Google Calendar.

Task endpoints never call Google; this worker job catches up instead, so a calendar
outage never blocks a manager. Every task is handled on its own: one failure is logged
by task id and error code and retried on the next run. Task text is not logged.
"""

import logging

from app.core.clock import COMPANY_TZ
from app.integrations.google_workspace.client import GoogleWorkspaceError
from app.modules.probation import repository

logger = logging.getLogger(__name__)


class ProbationCalendarSync:
    def __init__(self, session_factory, google, *, app_url, batch_size=20):
        self.session_factory = session_factory
        self.google = google
        self.app_url = app_url.rstrip("/")
        self.batch_size = batch_size

    async def run(self) -> int:
        """Return the number of tasks whose calendar event was changed."""
        return await self._remove_stale() + await self._push_pending()

    async def _remove_stale(self) -> int:
        async with self.session_factory() as session:
            rows = await repository.calendar_stale_events(session, self.batch_size)
        done = 0
        for task_id, event_id in rows:
            try:
                await self.google.cancel_event(event_id)
                async with self.session_factory.begin() as session:
                    await repository.clear_calendar_event(session, task_id, event_id)
            except GoogleWorkspaceError as exc:
                logger.warning("Probation event removal failed task_id=%s (%s)", task_id, exc)
                continue
            done += 1
        return done

    async def _push_pending(self) -> int:
        async with self.session_factory() as session:
            rows = await repository.calendar_pending_tasks(session, self.batch_size)
        done = 0
        for task, email in rows:
            try:
                event_id = await self._push(task, email)
                async with self.session_factory.begin() as session:
                    await repository.mark_calendar_synced(session, task.id, event_id, task.version)
            except GoogleWorkspaceError as exc:
                logger.warning("Probation event sync failed task_id=%s (%s)", task.id, exc)
                continue
            done += 1
        return done

    async def _push(self, task, email) -> str:
        due = task.due_at.astimezone(COMPANY_TZ)
        first_day = min(task.starts_on, due.date())
        title = f"Thử việc: {task.title}"
        description = "\n\n".join(
            part
            for part in (
                f"Hạn nộp: {due:%H:%M %d/%m/%Y}",
                task.description or "",
                f"Xem và nộp bài trên HR Chan: {self.app_url}/app/trainee",
            )
            if part
        )
        if task.calendar_event_id is not None:
            try:
                await self.google.update_all_day_event(
                    task.calendar_event_id, first_day, due.date(), title, description
                )
                return task.calendar_event_id
            except GoogleWorkspaceError as exc:
                if str(exc) != "not_found":
                    raise
                # Deleted by hand in Google: create it again.
        return await self.google.create_all_day_event(
            email, first_day, due.date(), title, description
        )
