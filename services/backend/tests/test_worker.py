from app.worker.settings import WorkerSettings
from app.worker.tasks import ping


async def test_worker_ping_task_returns_pong() -> None:
    result = await ping({})
    assert result == "pong"


def test_worker_settings_registers_ping() -> None:
    assert ping in WorkerSettings.functions
