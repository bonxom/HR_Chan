import asyncio

import pytest
import test_recruitment_worker as worker_suite

harness = worker_suite.harness


@pytest.fixture
def screening(harness, monkeypatch):
    from app import worker

    state = {
        "calls": 0,
        "closed": 0,
        "builds": 0,
        "hold": None,
        "error": None,
        "called": asyncio.Event(),
    }

    class Adapter:
        async def aclose(self):
            state["closed"] += 1
            harness.events.append("llm.closed")

    adapter = Adapter()

    def build(settings):
        state["builds"] += 1
        return adapter

    async def batch(factory, storage, llm, settings, **kwargs):
        state["calls"] += 1
        state["called"].set()
        assert llm is adapter
        if state["hold"] is not None:
            await state["hold"].wait()
        if state["error"]:
            raise state["error"]
        return 1

    monkeypatch.setattr(worker, "build_screening_llm", build)
    monkeypatch.setattr(worker, "screen_due_batch", batch)
    return state


async def test_screening_startup_schedule_and_close(harness, screening):
    from app import worker

    stop, task = await worker_suite.start_worker(harness, worker_suite.worker_settings())
    try:
        jobs = [
            job for job in harness.scheduler.jobs if job.options["id"] == worker.SCREENING_JOB_ID
        ]
        assert len(jobs) == 1
        assert jobs[0].options["max_instances"] == 1
        assert jobs[0].options["seconds"] == 15
        await asyncio.wait_for(screening["called"].wait(), 5)
        assert screening["calls"] == 1 and screening["builds"] == 1
        await worker_suite.invoke(jobs[0])
        assert screening["calls"] == 2
    finally:
        await worker_suite.stop_worker(stop, task)
    assert screening["closed"] == 1
    assert harness.events.index("llm.closed") < harness.events.index("engine.dispose")


async def test_screening_shutdown_drains_inflight_and_logs_safely(harness, screening, caplog):
    from app import worker

    stop, task = await worker_suite.start_worker(harness, worker_suite.worker_settings())
    screening["hold"] = asyncio.Event()
    job = next(
        job for job in harness.scheduler.jobs if job.options["id"] == worker.SCREENING_JOB_ID
    )
    running = asyncio.create_task(worker_suite.invoke(job))
    while screening["calls"] < 2:
        await asyncio.sleep(0)
    stop.set()
    await asyncio.sleep(0)
    assert not task.done() and screening["closed"] == 0
    screening["error"] = RuntimeError("credential-secret-value")
    screening["hold"].set()
    await running
    await asyncio.wait_for(task, 5)
    assert screening["closed"] == 1
    assert "RuntimeError" in caplog.text and "credential-secret-value" not in caplog.text
