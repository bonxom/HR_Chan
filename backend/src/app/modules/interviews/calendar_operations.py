"""Durable calendar work. Application locks prevent recovery racing an in-flight invite."""

import asyncio
import logging
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.core import clock
from app.integrations.google_workspace.client import GoogleWorkspaceError
from app.modules.applications.models import Application
from app.modules.interviews.models import CalendarOperation, Interview

logger = logging.getLogger(__name__)


def public_meet_link(interview):
    return interview.meet_link if interview.calendar_provider in ("google", "mcp") else None


async def cancel_owned_event(google, event_id, provider, calendar_id):
    if not event_id:
        return
    if provider == "fake" and google.provider != "fake":
        # Historical simulation is retired locally, never sent to a live provider.
        return
    if provider != google.provider or calendar_id != google.calendar_id:
        raise GoogleWorkspaceError("calendar_provider_mismatch")
    await google.cancel_event(event_id)


async def create_tracked_event(session_factory, google, application_id, email, start, end, title):
    if google.provider != "google":
        return await google.create_event(email, start, end, title)
    event_id = uuid4().hex
    async with session_factory.begin() as session:
        session.add(
            CalendarOperation(
                event_id=event_id,
                provider=google.provider,
                calendar_id=google.calendar_id,
                application_id=application_id,
                state="CREATING",
                next_attempt_at=clock.utcnow() + timedelta(minutes=2),
            )
        )
    # Intent survives timeout, cancellation, provider failure, and caller rollback.
    return await google.create_event(email, start, end, title, event_id=event_id)


async def link_event(session, event):
    if event.provider != "google":
        return
    row = await session.scalar(
        select(CalendarOperation)
        .where(
            CalendarOperation.provider == event.provider,
            CalendarOperation.calendar_id == event.calendar_id,
            CalendarOperation.event_id == event.event_id,
        )
        .with_for_update()
    )
    if row:
        row.state, row.updated_at = "LINKED", clock.utcnow()


async def queue_cleanup(session, application_id, event_id, provider, calendar_id):
    if not event_id:
        return
    now = clock.utcnow()
    await session.execute(
        insert(CalendarOperation)
        .values(
            event_id=event_id,
            provider=provider,
            calendar_id=calendar_id,
            application_id=application_id,
            state="CLEANUP",
            next_attempt_at=now,
        )
        .on_conflict_do_update(
            constraint="calendar_operation_event",
            set_={"state": "CLEANUP", "next_attempt_at": now, "updated_at": now},
        )
    )


class CalendarOperationSweep:
    def __init__(self, session_factory, google, *, timeout=10):
        self.session_factory, self.google = session_factory, google
        self.timeout = timeout

    async def run(self):
        now, count = clock.utcnow(), 0
        async with self.session_factory() as session:
            ids = list(
                await session.scalars(
                    select(CalendarOperation.id)
                    .where(
                        CalendarOperation.state.in_(("CREATING", "CLEANUP")),
                        CalendarOperation.next_attempt_at <= now,
                    )
                    .order_by(CalendarOperation.id)
                    .limit(32)
                )
            )
        for operation_id in ids:
            async with self.session_factory.begin() as session:
                # Follow the business lock order: application -> operation.
                identity = await session.get(CalendarOperation, operation_id)
                if identity is None:
                    continue
                app_id = identity.application_id
                app = await session.scalar(
                    select(Application.id)
                    .where(Application.id == app_id)
                    .with_for_update(skip_locked=True)
                )
                if app is None and await session.get(Application, app_id) is not None:
                    continue
                row = await session.scalar(
                    select(CalendarOperation)
                    .where(
                        CalendarOperation.id == operation_id,
                        CalendarOperation.state.in_(("CREATING", "CLEANUP")),
                        CalendarOperation.next_attempt_at <= now,
                    )
                    .with_for_update(skip_locked=True)
                    .execution_options(populate_existing=True)
                )
                if row is None:
                    continue
                linked = await session.scalar(
                    select(Interview.id)
                    .where(
                        Interview.google_event_id == row.event_id,
                        Interview.calendar_provider == row.provider,
                        Interview.calendar_id == row.calendar_id,
                        Interview.status != "CANCELLED",
                    )
                    .limit(1)
                )
                if linked is not None:
                    row.state, row.updated_at = "LINKED", now
                    continue
                try:
                    async with asyncio.timeout(self.timeout):
                        await cancel_owned_event(
                            self.google, row.event_id, row.provider, row.calendar_id
                        )
                except Exception:
                    row.attempts += 1
                    row.next_attempt_at = now + timedelta(
                        seconds=min(3600, 30 * 2 ** min(row.attempts, 7))
                    )
                    logger.warning("Calendar recovery pending operation_id=%s", row.id)
                else:
                    row.state = "CLEANED"
                    await session.execute(
                        update(Interview)
                        .where(
                            Interview.google_event_id == row.event_id,
                            Interview.calendar_provider == row.provider,
                            Interview.calendar_id == row.calendar_id,
                            Interview.status == "CANCELLED",
                        )
                        .values(needs_manual_calendar_fix=False)
                    )
                    count += 1
                row.updated_at = now
        return count
