from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from audioarr.config import Settings
from audioarr.main import create_app


@pytest.fixture
async def ui_client(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    static_dir = tmp_path / "static"
    (static_dir / "_app").mkdir(parents=True)
    (static_dir / "index.html").write_text("<html>app shell</html>")
    (static_dir / "_app" / "app.js").write_text("console.log('ui')")

    app = create_app(Settings(config_dir=tmp_path / "config", static_dir=static_dir))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        client.headers["X-Api-Key"] = await app.state.auth.create_api_key()
        yield client


async def test_root_serves_app_shell(ui_client: httpx.AsyncClient) -> None:
    response = await ui_client.get("/")

    assert response.status_code == 200
    assert "app shell" in response.text


async def test_static_asset_is_served(ui_client: httpx.AsyncClient) -> None:
    response = await ui_client.get("/_app/app.js")

    assert response.status_code == 200
    assert "console.log" in response.text


async def test_client_side_route_falls_back_to_app_shell(ui_client: httpx.AsyncClient) -> None:
    response = await ui_client.get("/library/some/deep/route")

    assert response.status_code == 200
    assert "app shell" in response.text


async def test_unknown_api_path_stays_a_json_404(ui_client: httpx.AsyncClient) -> None:
    response = await ui_client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert "app shell" not in response.text


async def test_api_without_login_is_a_json_401_not_the_app_shell(
    ui_client: httpx.AsyncClient,
) -> None:
    del ui_client.headers["X-Api-Key"]

    response = await ui_client.get("/api/v1/does-not-exist")

    assert response.status_code == 401
    assert response.json() == {"detail": "not logged in"}


async def test_ui_is_served_without_login(ui_client: httpx.AsyncClient) -> None:
    del ui_client.headers["X-Api-Key"]

    assert (await ui_client.get("/")).status_code == 200
    assert (await ui_client.get("/login")).status_code == 200
    assert (await ui_client.get("/_app/app.js")).status_code == 200


async def test_api_works_next_to_ui(ui_client: httpx.AsyncClient) -> None:
    response = await ui_client.get("/healthz")

    assert response.json() == {"status": "ok"}


async def test_api_only_without_built_ui(client: httpx.AsyncClient) -> None:
    response = await client.get("/")

    assert response.status_code == 404
