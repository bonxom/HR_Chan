# ruff: noqa: F811 - pytest fixtures imported from test_probation_tasks
"""Probation tasks are mirrored as all-day events on the trainee's Google Calendar."""

from datetime import date

import pytest
from sqlalchemy import text
from test_probation_tasks import (  # noqa: F401 - fixtures
    MANAGER,
    api,
    apply_cleanup,
    as_manager,
    create_task,
    make_world,
    scalar,
    task_body,
    world,
)

from app.integrations.google_workspace.client import FakeGoogleWorkspace, GoogleWorkspaceError
from app.modules.probation.calendar_sync import ProbationCalendarSync

pytestmark = pytest.mark.database
APP_URL = "https://hr.example.test"


class RecordingGoogle(FakeGoogleWorkspace):
    def __init__(self):
        super().__init__()
        self.log: list[tuple] = []
        self.fail_next = 0
        self.details: dict[str, tuple] = {}

    def _maybe_fail(self):
        if self.fail_next:
            self.fail_next -= 1
            raise GoogleWorkspaceError("tool_error")

    async def create_all_day_event(self, email, first_day, last_day, title, description):
        self._maybe_fail()
        event_id = await super().create_all_day_event(
            email, first_day, last_day, title, description
        )
        self.log.append(("create", event_id, email, first_day, last_day, title))
        self.details[event_id] = (title, description)
        return event_id

    async def update_all_day_event(self, event_id, first_day, last_day, title, description):
        self._maybe_fail()
        await super().update_all_day_event(event_id, first_day, last_day, title, description)
        self.log.append(("update", event_id, first_day, last_day, title))

    async def cancel_event(self, event_id):
        self._maybe_fail()
        await super().cancel_event(event_id)
        self.log.append(("delete", event_id))


@pytest.fixture
def google():
    return RecordingGoogle()


@pytest.fixture
def sync(session_factory, google):
    return ProbationCalendarSync(session_factory, google, app_url=APP_URL)


async def stored(session_factory, task_id):
    async with session_factory() as session:
        row = await session.execute(
            text(
                "SELECT calendar_event_id, calendar_synced_version, version"
                " FROM probation_tasks WHERE id=:t"
            ),
            {"t": task_id},
        )
        return row.one()


def due_on(day: date) -> str:
    return f"{day.isoformat()}T17:00:00+07:00"


async def test_new_task_gets_an_all_day_event_for_the_trainee(
    api, world, session_factory, google, sync
):
    task = await create_task(api, world, title="Viết API", due_at=due_on(date(2027, 1, 8)))

    assert await sync.run() == 1

    (entry,) = google.log
    kind, event_id, email, first_day, last_day, title = entry
    assert (kind, email, last_day, title) == (
        "create",
        world["trainee_email"],
        date(2027, 1, 8),
        "Thử việc: Viết API",
    )
    assert first_day == date.fromisoformat(task["starts_on"])
    description = google.details[event_id][1]
    assert "17:00 08/01/2027" in description and f"{APP_URL}/app/trainee" in description
    assert await stored(session_factory, task["id"]) == (event_id, 1, 1)

    assert await sync.run() == 0  # nothing left to do
    assert len(google.log) == 1


async def test_edit_updates_and_delete_removes_the_event(api, world, session_factory, google, sync):
    task = await create_task(api, world)
    await sync.run()
    event_id = google.log[0][1]
    path = f"{MANAGER}/probation-tasks/{task['id']}"

    response = await api(
        as_manager(world),
        "PATCH",
        path,
        json=task_body(title="Viết API v2", due_at=due_on(date(2027, 1, 15)), version=1),
    )
    assert response.status_code == 200, response.text
    assert await sync.run() == 1
    assert google.log[-1] == (
        "update",
        event_id,
        date.fromisoformat(task["starts_on"]),
        date(2027, 1, 15),
        "Thử việc: Viết API v2",
    )
    assert await stored(session_factory, task["id"]) == (event_id, 2, 2)

    response = await api(
        as_manager(world), "DELETE", path, json={"reason": "Giao trùng", "version": 2}
    )
    assert response.status_code == 204, response.text
    assert await sync.run() == 1
    assert google.log[-1] == ("delete", event_id)
    assert (await stored(session_factory, task["id"]))[0] is None
    assert await sync.run() == 0


async def test_concluded_probation_events_are_removed_and_not_recreated(
    api, world, session_factory, google, sync
):
    task = await create_task(api, world)
    await sync.run()
    event_id = google.log[0][1]
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "UPDATE probations SET status='PASSED', concluded_by=:m, concluded_at=now()"
                " WHERE id=:p"
            ),
            {"m": world["manager"], "p": world["probation"]},
        )

    assert await sync.run() == 1
    assert google.log[-1] == ("delete", event_id)
    assert (await stored(session_factory, task["id"]))[0] is None
    assert await sync.run() == 0


async def test_failure_is_retried_on_the_next_run(api, world, session_factory, google, sync):
    first = await create_task(api, world, title="Task A")
    second = await create_task(api, world, title="Task B")
    google.fail_next = 1

    assert await sync.run() == 1  # one failed, the other still synced
    assert await sync.run() == 1
    for task in (first, second):
        event_id, synced, version = await stored(session_factory, task["id"])
        assert event_id is not None and synced == version


async def test_missing_event_on_update_is_created_again(api, world, session_factory, google, sync):
    task = await create_task(api, world)
    await sync.run()
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "UPDATE probation_tasks SET calendar_event_id='gone', version=version+1 WHERE id=:t"
            ),
            {"t": task["id"]},
        )

    async def vanished(*args):
        raise GoogleWorkspaceError("not_found")

    google.update_all_day_event = vanished
    assert await sync.run() == 1
    event_id, synced, version = await stored(session_factory, task["id"])
    assert event_id not in (None, "gone") and synced == version


async def test_task_endpoints_never_wait_for_the_calendar(api, world, session_factory):
    # The API has no calendar dependency for tasks: creating works with no sync at all.
    task = await create_task(api, world)
    assert await stored(session_factory, task["id"]) == (None, None, 1)


async def test_other_concluded_probations_are_left_alone(
    api, apply_cleanup, session_factory, google, sync
):
    concluded = await make_world(session_factory, status="PASSED")
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "INSERT INTO probation_tasks (probation_id, title, due_at, created_by)"
                " VALUES (:p, 'Cũ', now() + interval '2 days', :m)"
            ),
            {"p": concluded["probation"], "m": concluded["manager"]},
        )
    assert await sync.run() == 0
    assert google.log == []
    assert (
        await scalar(
            session_factory,
            "SELECT count(*) FROM probation_tasks WHERE calendar_event_id IS NOT NULL",
        )
        == 0
    )
