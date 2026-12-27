from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

from app.modules.candidates.service import _reconcile_cv_file
from app.modules.probation.task_service import _reconcile_probation_files


class _FakeSession:
    def __init__(self, committed: bool, fail: bool = False):
        self._committed = committed
        self._fail = fail

    async def scalar(self, _stmt):
        if self._fail:
            raise RuntimeError("db unavailable")
        return 1 if self._committed else None


def _factory(committed: bool, fail: bool = False):
    @asynccontextmanager
    async def _ctx():
        yield _FakeSession(committed, fail)

    return _ctx


async def test_cv_reconcile_preserves_file_when_commit_succeeded() -> None:
    storage = AsyncMock()
    await _reconcile_cv_file(_factory(committed=True), storage, "key-1")
    storage.delete.assert_not_called()


async def test_cv_reconcile_deletes_file_when_commit_absent() -> None:
    storage = AsyncMock()
    await _reconcile_cv_file(_factory(committed=False), storage, "key-1")
    storage.delete.assert_awaited_once_with("key-1")


async def test_cv_reconcile_preserves_file_when_db_unreachable() -> None:
    storage = AsyncMock()
    await _reconcile_cv_file(_factory(committed=False, fail=True), storage, "key-1")
    storage.delete.assert_not_called()


async def test_probation_reconcile_preserves_files_when_committed_or_unknown() -> None:
    storage = AsyncMock()
    await _reconcile_probation_files(
        _factory(committed=True), storage, ["k1", "k2"], check=AsyncMock(return_value=True)
    )
    storage.delete.assert_not_called()

    await _reconcile_probation_files(
        _factory(committed=False), storage, ["k1", "k2"], check=AsyncMock(side_effect=RuntimeError)
    )
    storage.delete.assert_not_called()

    await _reconcile_probation_files(
        _factory(committed=False), storage, ["k1", "k2"], check=AsyncMock(return_value=False)
    )
    assert storage.delete.await_count == 2
