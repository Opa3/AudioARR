import pytest
from fastapi import FastAPI

from audioarr.api.deps import get_metadata

from ..fakes import FakeAdapters, FakeDownloadClient, FakeIndexer, FakeMetadata, default_fake


@pytest.fixture(autouse=True)
async def _no_background_jobs(app: FastAPI) -> None:
    """Jobs stay queued: API tests check what is queued, the pipeline has its own tests."""
    await app.state.job_worker.stop(grace=0)


@pytest.fixture
def metadata(app: FastAPI) -> FakeMetadata:
    """The app with an in-memory Audible."""
    fake = default_fake()
    app.dependency_overrides[get_metadata] = lambda: fake
    return fake


@pytest.fixture
async def prowlarr(app: FastAPI) -> FakeIndexer:
    """The app with Prowlarr configured and replaced by an in-memory indexer."""
    adapters = FakeAdapters()
    app.state.adapters = adapters
    await app.state.settings_store.update(
        "prowlarr", {"url": "http://prowlarr.test:9696", "api_key": "secret-key"}
    )
    return adapters.fake_indexer


@pytest.fixture
async def qbittorrent(app: FastAPI, prowlarr: FakeIndexer) -> FakeDownloadClient:
    """Prowlarr and qBittorrent configured, both in memory."""
    await app.state.settings_store.update("qbittorrent", {"url": "http://qbittorrent.test:8080"})
    client: FakeDownloadClient = app.state.adapters.fake_client
    return client
