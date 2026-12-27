import time
from pathlib import Path

import httpx

from app.core.config import Settings
from app.main import create_app
from app.worker import heartbeat_is_fresh, touch_heartbeat


async def test_health_stays_ok_while_ready_reports_503_when_db_unreachable() -> None:
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://hr_chan:bad@127.0.0.1:1/hr_chan",
    )
    app = create_app(settings=settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            health = await client.get("/health")
            ready = await client.get("/ready")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert ready.status_code == 503
    assert ready.json()["status"] == "not_ready"
    assert ready.json()["checks"]["database"] is False


def test_worker_heartbeat_freshness(tmp_path: Path) -> None:
    hb = tmp_path / "worker.hb"
    assert heartbeat_is_fresh(hb, max_age_seconds=90) is False
    touch_heartbeat(hb, now_epoch=time.time())
    assert heartbeat_is_fresh(hb, max_age_seconds=90) is True
    touch_heartbeat(hb, now_epoch=time.time() - 120)
    assert heartbeat_is_fresh(hb, max_age_seconds=90) is False
