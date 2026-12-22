import httpx

from audioarr import __version__
from audioarr.config import Settings
from audioarr.db.migrate import head_revision


async def test_healthz_reports_ok(client: httpx.AsyncClient) -> None:
    response = await client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_system_status(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/system/status")

    assert response.status_code == 200
    body = response.json()
    assert body["version"] == __version__
    assert body["db_revision"] == head_revision()
    assert body["uptime_seconds"] >= 0
    assert isinstance(body["ffprobe_available"], bool)


async def test_openapi_is_served_under_api(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/openapi.json")

    assert response.status_code == 200
    assert "/api/v1/system/status" in response.json()["paths"]


async def test_startup_creates_database(client: httpx.AsyncClient, settings: Settings) -> None:
    assert settings.database_path.is_file()
